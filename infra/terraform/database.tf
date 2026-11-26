resource "aws_db_subnet_group" "main" {
  name       = "dentavoice-${var.environment}"
  subnet_ids = aws_subnet.private[*].id
}

resource "aws_security_group" "db" {
  name   = "dentavoice-${var.environment}-db"
  vpc_id = aws_vpc.main.id
  ingress {
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.tasks.id]
  }
}

resource "aws_db_parameter_group" "pg16" {
  name   = "dentavoice-${var.environment}-pg16"
  family = "postgres16"
  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
  # Never log statements: bound values can contain PHI.
  parameter {
    name  = "log_statement"
    value = "none"
  }
}

resource "aws_db_instance" "main" {
  identifier                      = "dentavoice-${var.environment}"
  engine                          = "postgres"
  engine_version                  = "16"
  instance_class                  = var.db_instance_class
  allocated_storage               = 50
  max_allocated_storage           = 500
  storage_encrypted               = true
  kms_key_id                      = aws_kms_key.phi.arn
  username                        = "dentavoice"
  manage_master_user_password     = true
  master_user_secret_kms_key_id   = aws_kms_key.phi.arn
  db_subnet_group_name            = aws_db_subnet_group.main.name
  vpc_security_group_ids          = [aws_security_group.db.id]
  parameter_group_name            = aws_db_parameter_group.pg16.name
  multi_az                        = true
  publicly_accessible             = false
  backup_retention_period         = 30
  deletion_protection             = true
  performance_insights_enabled    = true
  performance_insights_kms_key_id = aws_kms_key.phi.arn
  copy_tags_to_snapshot           = true
  skip_final_snapshot             = false
  final_snapshot_identifier       = "dentavoice-${var.environment}-final"
}
