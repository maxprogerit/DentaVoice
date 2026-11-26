variable "region" {
  type    = string
  default = "us-east-1"
}

variable "environment" {
  type    = string
  default = "prod"
}

variable "domain_name" {
  description = "Public hostname, e.g. app.dentavoice.example"
  type        = string
}

variable "acm_certificate_arn" {
  description = "ACM certificate for domain_name"
  type        = string
}

variable "backend_image" {
  description = "ECR image URI for the backend"
  type        = string
}

variable "frontend_image" {
  description = "ECR image URI for the frontend"
  type        = string
}

variable "db_instance_class" {
  type    = string
  default = "db.t4g.medium"
}

variable "log_retention_days" {
  type    = number
  default = 400 # at least a year of audit-relevant logs
}
