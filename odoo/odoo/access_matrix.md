# Week 11 Access Control Matrix

This matrix is the BA mapping sheet used by `ingest_to_vector.py` to attach
document-level security metadata before writing chunks into ChromaDB.

| Article Title | Workspace Dimension | Access Role | Target Synonym List |
|---|---|---|---|
| IT Engineer Onboarding Protocol | it | it_staff | onboarding; welcome; new developer; new hire; engineering team |
| Network Security & System Firewall Policy | it | it_staff | network; firewall; system safety; port isolation; infrastructure protocol |
| HR Employee Disciplinary Action Policy | hr | hr_manager | disciplinary actions; employee violation; personnel warning; HR protocol |
| General Workspace Conduct Guideline | ops | public | public; welcoming environment; incoming personnel; workspace conduct |
| Acceptable Hardware Use Agreement | ops | public | hardware safety; computing equipment; acceptable use; disciplinary actions |
| PO Tax and Receipt Validation Practices | purchase | public | purchase order; vendor bill; tax receipt; PO validation |
| Sales Order Immediate Payment Follow-up Control | sales | public | sales order; payment follow-up; customer quotation |
| Timely Quotation Follow-up for High-Value Sales Orders | sales | public | quotation; high-value sales; customer follow-up |
| Early Purchase Confirmation for Premium Penthouse Products - P00030 | purchase | public | purchase confirmation; premium product; procurement |
| Bulk Purchasing Control for High-Demand Apartment Products | purchase | public | bulk purchase; demand control; procurement |

Dimension-to-role rule:

| Workspace Dimension | Default Access Role |
|---|---|
| hr | hr_manager |
| it | it_staff |
| legal | public |
| ops | public |
| sales | public |
| purchase | public |
