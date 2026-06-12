import json

from odoo import http
from odoo.http import request


class CityRiseAIController(http.Controller):
    @http.route("/ai-assistant", type="http", auth="public", website=True)
    def ai_assistant_page(self, **kwargs):
        user = request.env.user
        is_internal = bool(not user._is_public() and user.has_group("base.group_user"))
        return request.render("cityrise_ai_assistant.ai_assistant_page", {
            "is_internal": is_internal,
        })

    @http.route(
        "/cityrise_ai/ask",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        website=True,
    )
    def ask(self, **kwargs):
        try:
            payload = json.loads(request.httprequest.get_data(as_text=True) or "{}")
        except json.JSONDecodeError:
            payload = {}
        result = request.env["cityrise.ai.engine"].ask(
            payload.get("question", ""),
            visitor_name=payload.get("visitor_name"),
            visitor_email=payload.get("visitor_email"),
            visitor_phone=payload.get("visitor_phone"),
        )
        return request.make_json_response(result)
