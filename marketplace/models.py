"""The old marketplace, folded into the ERP (marketplace unification, phase 2).

Its models were removed; this app stays installed only so its migrations,
which other apps' history refers to, keep working. The marketplace now
lives in the ERP's own apps: quotations (RFQs, quotes), organizations
(marketplace profiles), messaging, sales and purchase."""


# Upload paths that old migrations (0018 and earlier) refer to by name.

def message_attachment_path(instance, filename):
    return f"message_attachments/{filename}"


def order_document_path(instance, filename):
    return f"order_documents/{filename}"
