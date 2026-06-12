import re
import unicodedata
from difflib import SequenceMatcher

from odoo import api, fields, models
from odoo.tools import html2plaintext


EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE_RE = re.compile(r"(?:(?:\+|00)\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?){2,5}\d{2,4}")
STOP_WORDS = {
    "anh", "chi", "ban", "toi", "minh", "cho", "hoi", "can", "muon", "ve", "la", "co",
    "khong", "bao", "nhieu", "gia", "san", "pham", "can", "ho", "cityrise", "shop",
}


class CityRiseAIConversation(models.Model):
    _name = "cityrise.ai.conversation"
    _description = "CityRise AI Conversation"
    _order = "create_date desc, id desc"

    question = fields.Text(required=True)
    answer = fields.Text()
    audience = fields.Selection(
        [("public", "Public Customer"), ("internal", "Internal Operator")],
        required=True,
        default="public",
    )
    confidence = fields.Selection(
        [("high", "High"), ("medium", "Medium"), ("low", "Low"), ("lead", "Lead Created")],
        default="high",
    )
    intent = fields.Char()
    source_summary = fields.Char()
    user_id = fields.Many2one("res.users", default=lambda self: self.env.user)
    partner_id = fields.Many2one("res.partner")
    contact_name = fields.Char()
    contact_email = fields.Char()
    contact_phone = fields.Char()
    lead_id = fields.Many2one("crm.lead", readonly=True)


class CityRiseAIEngine(models.AbstractModel):
    _name = "cityrise.ai.engine"
    _description = "CityRise AI Guarded Answer Engine"

    @api.model
    def ask(self, question, visitor_name=None, visitor_email=None, visitor_phone=None):
        question = (question or "").strip()
        is_internal = self._is_internal_user(self.env.user)
        contact = self._extract_contact(question, visitor_name, visitor_email, visitor_phone)
        if not question:
            return self._result(
                "Bạn muốn hỏi CityRise về sản phẩm, công ty, hỗ trợ khách hàng hay cần nhân viên tư vấn?",
                "low",
                is_internal,
                question,
                contact,
                intent="empty",
                suggestions=self._suggestions(is_internal),
            )

        intent = self._detect_intent(question)
        if self._is_public_privacy_request(question) and not is_internal:
            return self._result(
                self._public_privacy_answer(),
                "high",
                is_internal,
                question,
                contact,
                intent="privacy_guard",
                sources=["Quy tắc phân quyền CityRise"],
                suggestions=["Tôi muốn tư vấn căn hộ 90x", "Danh sách sản phẩm đang bán"],
            )

        if self._wants_human(question):
            return self._lead_or_contact_request(question, contact, is_internal, intent="lead_request")

        handlers = {
            "database": lambda: self._answer_database_overview(is_internal),
            "staff": lambda: self._answer_staff(question, is_internal),
            "business": lambda: self._answer_internal_business(question, is_internal),
            "helpdesk": lambda: self._answer_helpdesk(is_internal),
            "product": lambda: self._answer_products(question),
            "company": lambda: self._answer_company(is_internal),
            "website": lambda: self._answer_website_content(question),
        }
        answer, sources, suggestions, confidence = handlers.get(intent, handlers["product"])()
        if answer:
            return self._result(
                answer,
                confidence,
                is_internal,
                question,
                contact,
                intent=intent,
                sources=sources,
                suggestions=suggestions,
            )

        return self._lead_or_contact_request(question, contact, is_internal, intent="fallback")

    def _result(
        self,
        answer,
        confidence,
        is_internal,
        question,
        contact=None,
        lead=False,
        intent=False,
        sources=None,
        suggestions=None,
    ):
        contact = contact or {}
        sources = sources or []
        suggestions = suggestions or self._suggestions(is_internal)
        if not is_internal:
            answer = self._sanitize_public_answer(answer)
        values = {
            "question": question or "",
            "answer": answer,
            "audience": "internal" if is_internal else "public",
            "confidence": "lead" if lead else confidence,
            "intent": intent,
            "source_summary": ", ".join(sources[:4]),
            "user_id": self.env.user.id,
            "partner_id": self.env.user.partner_id.id if self.env.user.partner_id else False,
            "contact_name": contact.get("name"),
            "contact_email": contact.get("email"),
            "contact_phone": contact.get("phone"),
        }
        conversation = self.env["cityrise.ai.conversation"].sudo().create(values)
        return {
            "answer": answer,
            "confidence": values["confidence"],
            "audience": values["audience"],
            "intent": intent,
            "sources": sources,
            "suggestions": suggestions,
            "conversation_id": conversation.id,
            "need_contact": confidence == "low" and not lead,
            "lead_id": False,
        }

    def _lead_or_contact_request(self, question, contact, is_internal, intent="fallback"):
        if contact.get("email") or contact.get("phone"):
            lead = self._create_lead(question, contact)
            answer = (
                "Mình đã ghi nhận yêu cầu của bạn cho đội ngũ CityRise. "
                "Một nhân viên sẽ dùng thông tin bạn cung cấp để liên hệ tư vấn."
            )
            response = self._result(
                answer,
                "lead",
                is_internal,
                question,
                contact,
                lead=True,
                intent=intent,
                sources=["CRM Lead"],
                suggestions=["Xem căn hộ rẻ nhất", "Danh sách căn hộ cao cấp"],
            )
            conversation = self.env["cityrise.ai.conversation"].sudo().browse(response["conversation_id"])
            conversation.lead_id = lead.id
            response["lead_id"] = lead.id
            response["need_contact"] = False
            return response
        answer = (
            "Mình chưa có đủ dữ liệu để trả lời chắc chắn. "
            "Bạn có thể để lại tên và số điện thoại hoặc email để CityRise tư vấn trực tiếp."
        )
        return self._result(
            answer,
            "low",
            is_internal,
            question,
            contact,
            intent=intent,
            sources=["CRM Lead"],
            suggestions=["Tư vấn căn hộ r12, số điện thoại 0909123456", "Danh sách sản phẩm đang bán"],
        )

    def _create_lead(self, question, contact):
        name = contact.get("name") or self.env.user.name or "Website Visitor"
        return self.env["crm.lead"].sudo().create({
            "name": "AI Assistant - Customer request",
            "contact_name": name,
            "email_from": contact.get("email"),
            "phone": contact.get("phone"),
            "type": "lead",
            "description": "Created by CityRise AI Assistant.\n\nQuestion:\n%s\n" % question,
        })

    def _detect_intent(self, question):
        q = self._norm(question)
        if any(word in q for word in ["database", "du lieu", "bang nao", "he thong co gi", "tong quan"]):
            return "database"
        if self._is_internal_business_question(question):
            return "business"
        if self._is_helpdesk_question(question):
            return "helpdesk"
        if self._is_product_question(question):
            return "product"
        if any(word in q for word in ["trang web", "website", "lien he", "appointment", "dat lich", "help"]):
            return "website"
        if self._is_company_question(question):
            return "company"
        if self._is_staff_question(question):
            return "staff"
        return "product"

    def _extract_contact(self, question, visitor_name, visitor_email, visitor_phone):
        email = (visitor_email or "").strip()
        phone = (visitor_phone or "").strip()
        name = (visitor_name or "").strip()
        if not email:
            match = EMAIL_RE.search(question or "")
            email = match.group(0) if match else ""
        if not phone:
            matches = [m.group(0).strip() for m in PHONE_RE.finditer(question or "")]
            phone = next((m for m in matches if len(re.sub(r"\D", "", m)) >= 8), "")
        return {"name": name, "email": email, "phone": phone}

    def _is_internal_user(self, user):
        return bool(not user._is_public() and user.has_group("base.group_user"))

    def _norm(self, text):
        text = (text or "").lower()
        text = text.replace("đ", "d").replace("Đ", "d")
        text = unicodedata.normalize("NFKD", text)
        text = "".join(ch for ch in text if not unicodedata.combining(ch))
        return re.sub(r"\s+", " ", text).strip()

    def _tokens(self, text):
        return [token for token in re.findall(r"[a-z0-9]+", self._norm(text)) if token not in STOP_WORDS]

    def _plain(self, html):
        return html2plaintext(html or "").strip()

    def _money(self, amount):
        return f"{amount:,.0f} đ"

    def _sanitize_public_answer(self, answer):
        answer = EMAIL_RE.sub("[email đã ẩn]", answer or "")
        return PHONE_RE.sub("[số điện thoại đã ẩn]", answer)

    def _suggestions(self, is_internal):
        public = [
            "Danh sách sản phẩm đang bán",
            "Căn hộ rẻ nhất là gì?",
            "Căn hộ 90x giá bao nhiêu?",
            "Tôi cần tư vấn căn hộ r12",
        ]
        if not is_internal:
            return public
        return public + [
            "Tổng quan database",
            "Tình hình helpdesk",
            "Thông tin nhân viên",
            "Tổng sales và purchase",
        ]

    def _is_product_question(self, question):
        q = self._norm(question)
        keywords = [
            "san pham", "product", "shop", "can ho", "gia", "bao nhieu", "bao gia",
            "biet thu", "nha", "mua", "danh sach", "re nhat", "dat nhat", "duoi",
            "tren", "ty", "cao cap", "so sanh",
        ]
        product_names = self._product_records().mapped("name")
        return any(word in q for word in keywords) or any(self._norm(name) in q for name in product_names)

    def _is_company_question(self, question):
        q = self._norm(question)
        return any(word in q for word in ["cong ty", "cityrise", "dia chi", "lien he", "gioi thieu"])

    def _is_staff_question(self, question):
        q = self._norm(question)
        return any(word in q for word in [
            "nhan vien", "nguoi lam", "salesperson", "sale", "buyer", "van hanh",
            "truong", "hoa", "minh", "anh tu", "pham anh tu", "admin", "administrator",
        ])

    def _is_helpdesk_question(self, question):
        q = self._norm(question)
        return any(word in q for word in ["helpdesk", "ho tro", "ticket", "khieu nai", "bao loi", "cham soc", "sla"])

    def _is_internal_business_question(self, question):
        q = self._norm(question)
        return any(word in q for word in [
            "don hang", "sales order", "purchase", "mua hang", "bao gia", "rfq",
            "doanh thu", "nha cung cap", "tong tien", "quotation",
        ])

    def _wants_human(self, question):
        q = self._norm(question)
        return any(word in q for word in [
            "goi lai", "tu van", "lien he toi", "contact me", "nhan vien goi",
            "gap nhan vien", "dat lich", "hen lich", "xem nha",
        ])

    def _is_public_privacy_request(self, question):
        q = self._norm(question)
        wants_contact = any(word in q for word in ["so dien thoai", "sdt", "phone", "email", "mail", "login"])
        wants_person = self._is_staff_question(question)
        wants_internal = any(word in q for word in [
            "luong", "mat khau", "password", "noi bo", "don hang", "purchase",
            "doanh thu", "database", "rfq", "bao cao",
        ])
        return (wants_contact and wants_person) or wants_internal

    def _public_privacy_answer(self):
        return (
            "Mình có thể cung cấp tên và vai trò chung của nhân sự CityRise, "
            "nhưng không chia sẻ email, số điện thoại cá nhân, login hoặc dữ liệu nội bộ. "
            "Nếu bạn cần tư vấn, hãy để lại thông tin liên hệ để đội ngũ CityRise hỗ trợ."
        )

    def _product_records(self):
        return self.env["product.template"].sudo().search(
            [("website_published", "=", True), ("sale_ok", "=", True)],
            order="website_sequence asc, id asc",
            limit=120,
        )

    def _answer_products(self, question):
        products = self._product_records()
        if not products:
            return False, ["product.template"], self._suggestions(False), "low"
        q = self._norm(question)
        filters = self._extract_price_filters(q)
        matched = self._rank_products(products, question)
        source_note = "product.template"

        if filters:
            min_price, max_price = filters
            matched = products.filtered(
                lambda product: (min_price is None or product.list_price >= min_price)
                and (max_price is None or product.list_price <= max_price)
            )
            source_note = "product.template + price filter"
        elif "re nhat" in q or "gia thap" in q:
            matched = products.sorted("list_price")[:5]
        elif "dat nhat" in q or "gia cao" in q:
            matched = products.sorted("list_price", reverse=True)[:5]
        elif any(word in q for word in ["danh sach", "tat ca", "san pham", "shop", "can ho"]) and not matched:
            matched = products[:15]

        if not matched:
            matched = products[:8]
        limit = 15 if any(word in q for word in ["danh sach", "tat ca"]) or filters else 6
        matched = matched[:limit]
        lines = []
        for product in matched:
            line = f"- {product.name}: {self._money(product.list_price)}"
            if product.compare_list_price and product.compare_list_price > product.list_price:
                line += f" (giá cũ {self._money(product.compare_list_price)})"
            description = self._plain(product.description_sale or product.website_description)
            if len(matched) <= 3 and description:
                line += f". {description}"
            lines.append(line)
        header = "Mình tìm thấy %s sản phẩm phù hợp trên shop CityRise:" % len(matched)
        if filters and not matched:
            header = "Mình chưa thấy sản phẩm nào khớp khoảng giá đó. Một vài sản phẩm đang bán:"
            lines = [f"- {product.name}: {self._money(product.list_price)}" for product in products[:6]]
        answer = header + "\n" + "\n".join(lines) + "\nBạn có thể xem chi tiết tại /shop."
        return answer, [source_note, "website_sale"], ["Căn hộ rẻ nhất là gì?", "Căn hộ từ 10 đến 15 tỷ", "Tôi cần tư vấn căn hộ này"], "high"

    def _rank_products(self, products, question):
        q_norm = self._norm(question)
        q_tokens = set(self._tokens(question))
        ranked = []
        for product in products:
            name_norm = self._norm(product.name)
            name_tokens = set(self._tokens(product.name))
            score = 0
            if name_norm and name_norm in q_norm:
                score += 100
            score += len(q_tokens & name_tokens) * 12
            for token in q_tokens:
                if token in name_norm:
                    score += 7
            score += int(SequenceMatcher(None, q_norm, name_norm).ratio() * 20)
            if score >= 18:
                ranked.append((score, product))
        ranked.sort(key=lambda item: (-item[0], item[1].website_sequence, item[1].id))
        return self.env["product.template"].browse([product.id for _, product in ranked])

    def _extract_price_filters(self, q):
        number_unit = r"(\d+(?:[.,]\d+)?)\s*(ty|ti|trieu|nghin|k|m|b)?"
        range_match = re.search(r"(?:tu|khoang)\s*%s\s*(?:den|toi|-)\s*%s" % (number_unit, number_unit), q)
        if range_match:
            first = self._amount_from_match(range_match.group(1), range_match.group(2) or range_match.group(4))
            second = self._amount_from_match(range_match.group(3), range_match.group(4) or range_match.group(2))
            return min(first, second), max(first, second)
        max_match = re.search(r"(?:duoi|nho hon|it hon|<=|khong qua)\s*%s" % number_unit, q)
        if max_match:
            return None, self._amount_from_match(max_match.group(1), max_match.group(2))
        min_match = re.search(r"(?:tren|lon hon|cao hon|>=|tu)\s*%s" % number_unit, q)
        if min_match:
            return self._amount_from_match(min_match.group(1), min_match.group(2)), None
        return None

    def _amount_from_match(self, value, unit):
        amount = float((value or "0").replace(",", "."))
        unit = unit or "ty"
        if unit in ("ty", "ti", "b"):
            return amount * 1_000_000_000
        if unit in ("trieu", "m"):
            return amount * 1_000_000
        if unit in ("nghin", "k"):
            return amount * 1_000
        return amount

    def _answer_company(self, is_internal):
        company = self.env.company.sudo()
        parts = [
            f"{company.name or 'CityRise'} là website bán và tư vấn bất động sản/căn hộ.",
            "Khách hàng có thể xem sản phẩm tại /shop, gửi yêu cầu qua Contact Us hoặc dùng AI Assistant để được gợi ý sản phẩm.",
        ]
        if is_internal:
            contact = []
            if company.phone:
                contact.append(f"điện thoại công ty: {company.phone}")
            if company.email:
                contact.append(f"email công ty: {company.email}")
            if contact:
                parts.append("Thông tin nội bộ: " + ", ".join(contact) + ".")
        return " ".join(parts), ["res.company", "website"], ["Danh sách sản phẩm đang bán", "Tôi cần tư vấn"], "high"

    def _answer_website_content(self, question):
        q = self._norm(question)
        pages = self.env["website.page"].sudo().search([("website_published", "=", True)], limit=80)
        scored = []
        for page in pages:
            text = self._norm((page.name or "") + " " + (page.url or "") + " " + self._plain(page.arch or ""))
            score = sum(1 for token in self._tokens(q) if token in text)
            if score:
                scored.append((score, page))
        scored.sort(key=lambda item: -item[0])
        pages = [page for _, page in scored[:4]]
        if not pages:
            pages = self.env["website.page"].sudo().search([("url", "in", ["/shop", "/contactus", "/help", "/appointment"])])
        lines = [f"- {page.name}: {page.url}" for page in pages if page.url]
        answer = "Các trang hữu ích trên website CityRise:\n" + "\n".join(lines or ["- Shop: /shop", "- Contact Us: /contactus"])
        return answer, ["website.page"], ["Mở shop", "Tôi muốn đặt lịch xem nhà", "Tôi cần hỗ trợ"], "high"

    def _answer_staff(self, question, is_internal):
        employees = self.env["hr.employee"].sudo().search([], order="name", limit=30)
        users = self.env["res.users"].sudo().search([("share", "=", False), ("active", "=", True)], order="name", limit=30)
        if is_internal:
            lines = []
            seen = set()
            for employee in employees:
                seen.add(employee.user_id.id)
                details = [employee.name]
                if employee.job_title:
                    details.append(employee.job_title)
                if employee.department_id:
                    details.append(employee.department_id.name)
                if employee.work_email:
                    details.append(f"email: {employee.work_email}")
                if employee.work_phone:
                    details.append(f"phone: {employee.work_phone}")
                if employee.mobile_phone:
                    details.append(f"mobile: {employee.mobile_phone}")
                lines.append("- " + " | ".join(details))
            for user in users.filtered(lambda item: item.id not in seen):
                details = [user.name]
                if user.login:
                    details.append(f"login: {user.login}")
                if user.partner_id.email:
                    details.append(f"email: {user.partner_id.email}")
                if user.partner_id.phone:
                    details.append(f"phone: {user.partner_id.phone}")
                lines.append("- " + " | ".join(details))
            return "Thông tin nhân sự nội bộ:\n" + "\n".join(lines[:24]), ["hr.employee", "res.users"], ["Tổng sales và purchase", "Tình hình helpdesk"], "high"
        public_people = []
        for employee in employees[:8]:
            role = employee.job_title or employee.department_id.name or "nhân sự CityRise"
            public_people.append(f"- {employee.name}: {role}")
        if not public_people:
            public_people = [f"- {user.name}: nhân sự CityRise" for user in users[:8]]
        answer = (
            "Một số nhân sự CityRise có thể hỗ trợ khách hàng:\n"
            + "\n".join(public_people)
            + "\nMình không chia sẻ email, số điện thoại cá nhân hoặc login. Bạn có thể để lại nhu cầu để CityRise liên hệ."
        )
        return answer, ["hr.employee public fields", "res.users public fields"], ["Tôi cần tư vấn căn hộ", "Danh sách sản phẩm"], "high"

    def _answer_helpdesk(self, is_internal):
        teams = self.env["cityrise.helpdesk.team"].sudo().search([], order="sequence, name")
        if not teams:
            return "CityRise có bộ phận hỗ trợ khách hàng. Bạn có thể gửi yêu cầu qua Contact Us.", ["cityrise.helpdesk.team"], ["Contact Us"], "medium"
        if not is_internal:
            return (
                "CityRise có đội hỗ trợ khách hàng để tiếp nhận câu hỏi về sản phẩm, lịch xem nhà và yêu cầu sau bán. "
                "Bạn có thể để lại thông tin liên hệ để nhân viên hỗ trợ."
            ), ["cityrise.helpdesk.team public"], ["Tôi cần hỗ trợ căn hộ 90x", "Tôi muốn đặt lịch xem nhà"], "high"
        lines = []
        for team in teams:
            lines.append(
                f"- {team.name}: open {team.open_ticket_count}, "
                f"unassigned {team.unassigned_ticket_count}, urgent {team.urgent_ticket_count}, "
                f"failed {team.failed_ticket_count}, closed {team.closed_ticket_count}"
            )
        return "Tình hình Helpdesk nội bộ:\n" + "\n".join(lines), ["cityrise.helpdesk.team", "cityrise.helpdesk.ticket"], ["Thông tin nhân viên", "Tổng quan database"], "high"

    def _answer_internal_business(self, question, is_internal):
        if not is_internal:
            return (
                "Mình không thể chia sẻ dữ liệu đơn hàng, mua hàng hoặc doanh thu nội bộ. "
                "Mình có thể hỗ trợ bạn về sản phẩm đang bán trên shop."
            ), ["Quy tắc phân quyền CityRise"], ["Danh sách sản phẩm đang bán", "Căn hộ rẻ nhất"], "high"
        lines = []
        if "sale.order" in self.env:
            orders = self.env["sale.order"].sudo().search([])
            confirmed = orders.filtered(lambda order: order.state in ("sale", "done"))
            total = sum(confirmed.mapped("amount_total"))
            lines.append(f"Sales: {len(orders)} báo giá/đơn, {len(confirmed)} đơn đã xác nhận, tổng {self._money(total)}.")
        if "purchase.order" in self.env:
            purchases = self.env["purchase.order"].sudo().search([])
            confirmed_po = purchases.filtered(lambda order: order.state in ("purchase", "done"))
            total_po = sum(confirmed_po.mapped("amount_total"))
            lines.append(f"Purchase: {len(purchases)} RFQ/PO, {len(confirmed_po)} PO đã xác nhận, tổng {self._money(total_po)}.")
        answer = "\n".join(lines) if lines else "Chưa tìm thấy dữ liệu sales/purchase trong database."
        return answer, ["sale.order", "purchase.order"], ["Tình hình helpdesk", "Thông tin nhân viên"], "high"

    def _answer_database_overview(self, is_internal):
        if not is_internal:
            answer = (
                "Với khách hàng, mình chỉ dùng dữ liệu công khai như sản phẩm trên shop, trang website và thông tin hỗ trợ chung. "
                "Dữ liệu nội bộ như đơn hàng, mua hàng, nhân viên, email và số điện thoại được bảo vệ."
            )
            return answer, ["Quy tắc phân quyền CityRise"], ["Danh sách sản phẩm", "Tôi cần tư vấn"], "high"
        model_counts = []
        for model, label in [
            ("product.template", "Products"),
            ("sale.order", "Sales Orders"),
            ("purchase.order", "Purchase Orders"),
            ("crm.lead", "CRM Leads"),
            ("cityrise.helpdesk.ticket", "Helpdesk Tickets"),
            ("hr.employee", "Employees"),
            ("res.partner", "Contacts"),
        ]:
            if model in self.env:
                model_counts.append(f"- {label}: {self.env[model].sudo().search_count([])}")
        return "Tổng quan dữ liệu CityRise:\n" + "\n".join(model_counts), ["ir.model", "Odoo ORM"], ["Tổng sales và purchase", "Tình hình helpdesk"], "high"
