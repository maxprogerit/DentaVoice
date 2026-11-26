# Secret values are set out of band (console/CLI), never through Terraform state.
locals {
  app_secrets = [
    "JWT_SECRET", "VAPI_WEBHOOK_SECRET", "VAPI_API_KEY", "ANTHROPIC_API_KEY",
    "GOOGLE_CLIENT_SECRET", "APP_DB_PASSWORD", "DATABASE_URL", "MIGRATIONS_DATABASE_URL",
  ]
}

resource "aws_secretsmanager_secret" "app" {
  for_each   = toset(local.app_secrets)
  name       = "dentavoice/${var.environment}/${each.key}"
  kms_key_id = aws_kms_key.phi.arn
}

resource "aws_cloudwatch_log_group" "backend" {
  name              = "/dentavoice/${var.environment}/backend"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.phi.arn
}

resource "aws_cloudwatch_log_group" "frontend" {
  name              = "/dentavoice/${var.environment}/frontend"
  retention_in_days = var.log_retention_days
  kms_key_id        = aws_kms_key.phi.arn
}

resource "aws_cloudwatch_log_group" "flow" {
  name              = "/dentavoice/${var.environment}/vpc-flow"
  retention_in_days = 90
  kms_key_id        = aws_kms_key.phi.arn
}

data "aws_iam_policy_document" "flow_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["vpc-flow-logs.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "flow_logs" {
  name               = "dentavoice-${var.environment}-flow-logs"
  assume_role_policy = data.aws_iam_policy_document.flow_assume.json
}

resource "aws_iam_role_policy" "flow_logs" {
  role = aws_iam_role.flow_logs.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
      Resource = "${aws_cloudwatch_log_group.flow.arn}:*"
    }]
  })
}
