# -----------------------------------------------------------------------------
# Isolated DB Subnet Group (2 Private Isolated Subnets across 2 AZs)
# -----------------------------------------------------------------------------
resource "aws_db_subnet_group" "main" {
  name        = "${local.name_prefix}-db-subnet-group"
  description = "Isolated subnets for RDS PostgreSQL instance."
  subnet_ids  = aws_subnet.db[*].id

  tags = {
    Name = "${local.name_prefix}-db-subnet-group"
  }
}

# -----------------------------------------------------------------------------
# Private RDS PostgreSQL Instance (Free Tier Friendly: db.t3.micro, 20 GB gp3)
# -----------------------------------------------------------------------------
resource "aws_db_instance" "main" {
  identifier     = "${local.name_prefix}-postgres"
  engine         = "postgres"
  engine_version = var.db_engine_version
  instance_class = var.db_instance_class

  allocated_storage     = var.db_allocated_storage
  max_allocated_storage = 0 # Disable autoscaling to keep demo strictly Free Tier sized
  storage_type          = "gp3"
  storage_encrypted     = true

  db_name  = var.db_name
  username = var.db_username
  password = var.db_password
  port     = 5432

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.db.id]
  publicly_accessible    = false

  # Single-AZ keeps this Free Tier eligible. Set multi_az = true for production HA.
  multi_az = false

  backup_retention_period    = 1
  auto_minor_version_upgrade = true

  # Demo-friendly cleanup flags.
  # For production, set skip_final_snapshot = false and deletion_protection = true.
  skip_final_snapshot = true
  deletion_protection = false

  tags = {
    Name = "${local.name_prefix}-postgres"
  }
}
