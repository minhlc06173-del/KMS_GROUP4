# Week 10 Contribution Log

Each member self-declares the specific work handled for the Week 10 KMS module and API discovery deliverables.

| Student ID | Name | Role | Specific Task Handled | % Contribution | Peer Sign-off |
|---|---|---|---|---:|---|
| [22202008] | [TRUNG HOA] | Dev | Built the custom Odoo module `kms_knowledge`, implemented the `kms.knowledge.article` schema with hierarchy, dimensions, rich-text content, and metadata tags; configured access rights and views; updated the Knowledge frontend to use the custom model; and developed the XML-RPC discovery script for external data retrieval. | 25% | Verified |


## Dev Accountability Notes

- Custom schema construction: `addons/kms_knowledge/models/knowledge_article.py`
- Odoo access/views: `addons/kms_knowledge/security/ir.model.access.csv`, `addons/kms_knowledge/views/knowledge_views.xml`
- External XML-RPC retrieval: `scripts/kms_xmlrpc_discovery.py`
