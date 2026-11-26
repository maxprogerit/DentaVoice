# One customer-managed key encrypts RDS, logs and secrets, and wraps the per-clinic data keys.
# In code, app/core/crypto.py's LocalKeyWrapper becomes KMS Encrypt/Decrypt in prod; callers don't change.
resource "aws_kms_key" "phi" {
  description             = "DentaVoice ${var.environment} PHI key"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy                  = data.aws_iam_policy_document.kms.json
}

resource "aws_kms_alias" "phi" {
  name          = "alias/dentavoice-${var.environment}-phi"
  target_key_id = aws_kms_key.phi.key_id
}

data "aws_caller_identity" "current" {}

data "aws_iam_policy_document" "kms" {
  statement {
    sid       = "AccountAdmin"
    actions   = ["kms:*"]
    resources = ["*"]
    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${data.aws_caller_identity.current.account_id}:root"]
    }
  }
  statement {
    sid       = "CloudWatchLogs"
    actions   = ["kms:Encrypt", "kms:Decrypt", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:Describe*"]
    resources = ["*"]
    principals {
      type        = "Service"
      identifiers = ["logs.${var.region}.amazonaws.com"]
    }
  }
}
