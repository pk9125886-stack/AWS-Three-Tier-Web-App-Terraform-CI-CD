data "aws_ami" "amazon_linux_2023" {
  most_recent = true
  owners      = ["amazon"]

  filter {
    name   = "name"
    values = ["al2023-ami-2023.*-x86_64"]
  }

  filter {
    name   = "virtualization-type"
    values = ["hvm"]
  }

  filter {
    name   = "architecture"
    values = ["x86_64"]
  }
}

locals {
  ecr_registry = split("/", var.container_image_uri)[0]
}

# -----------------------------------------------------------------------------
# IAM Role & Instance Profile for Private EC2 Instances
#   - Pull container images from private AWS ECR
#   - Connect securely via AWS Systems Manager (SSM) Session Manager without
#     opening SSH port 22 or managing .pem keys / bastion hosts
# -----------------------------------------------------------------------------
resource "aws_iam_role" "ec2_app" {
  name = "${local.name_prefix}-ec2-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "ec2.amazonaws.com" }
        Action    = "sts:AssumeRole"
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "ecr_read_only" {
  role       = aws_iam_role.ec2_app.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryReadOnly"
}

resource "aws_iam_role_policy_attachment" "ssm_core" {
  role       = aws_iam_role.ec2_app.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "ec2_app" {
  name = "${local.name_prefix}-ec2-profile"
  role = aws_iam_role.ec2_app.name
}

# -----------------------------------------------------------------------------
# Application Load Balancer (Public Tier)
# -----------------------------------------------------------------------------
resource "aws_lb" "main" {
  name               = "${local.name_prefix}-alb"
  internal           = false
  load_balancer_type = "application"
  security_groups    = [aws_security_group.alb.id]
  subnets            = aws_subnet.public[*].id

  enable_deletion_protection = false

  tags = {
    Name = "${local.name_prefix}-alb"
  }
}

resource "aws_lb_target_group" "app" {
  name                 = "${local.name_prefix}-tg"
  port                 = var.app_port
  protocol             = "HTTP"
  vpc_id               = aws_vpc.main.id
  target_type          = "instance"
  deregistration_delay = 30

  health_check {
    enabled             = true
    path                = "/health"
    protocol            = "HTTP"
    port                = "traffic-port"
    matcher             = "200"
    interval            = 30
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  tags = {
    Name = "${local.name_prefix}-tg"
  }
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.main.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app.arn
  }
}

# -----------------------------------------------------------------------------
# EC2 Launch Template (Private App Tier)
# -----------------------------------------------------------------------------
# Production note: For enterprise workloads, fetch DB_PASSWORD from AWS Secrets
# Manager or SSM Parameter Store inside user_data instead of passing it directly.
resource "aws_launch_template" "app" {
  name_prefix            = "${local.name_prefix}-lt-"
  image_id               = data.aws_ami.amazon_linux_2023.id
  instance_type          = var.ec2_instance_type
  update_default_version = true

  iam_instance_profile {
    name = aws_iam_instance_profile.ec2_app.name
  }

  vpc_security_group_ids = [aws_security_group.app.id]

  # Enforce IMDSv2 for stronger instance metadata security
  metadata_options {
    http_endpoint               = "enabled"
    http_tokens                 = "required"
    http_put_response_hop_limit = 2
  }

  block_device_mappings {
    device_name = "/dev/xvda"

    ebs {
      volume_size           = 12
      volume_type           = "gp3"
      encrypted             = true
      delete_on_termination = true
    }
  }

  user_data = base64encode(<<-EOF
    #!/bin/bash
    set -euo pipefail
    exec > >(tee /var/log/user-data.log | logger -t user-data -s 2>/dev/console) 2>&1

    echo "=== Installing Docker ==="
    dnf update -y
    dnf install -y docker
    systemctl enable --now docker

    echo "=== Fetching EC2 Instance ID via IMDSv2 ==="
    IMDS_TOKEN=$(curl -sS -X PUT "http://169.254.169.254/latest/api/token" \
      -H "X-aws-ec2-metadata-token-ttl-seconds: 21600")
    INSTANCE_ID=$(curl -sS -H "X-aws-ec2-metadata-token: $${IMDS_TOKEN}" \
      "http://169.254.169.254/latest/meta-data/instance-id")

    echo "=== Authenticating to Amazon ECR ==="
    aws ecr get-login-password --region "${var.aws_region}" | \
      docker login --username AWS --password-stdin "${local.ecr_registry}"

    echo "=== Pulling application container image ==="
    docker pull "${var.container_image_uri}"

    echo "=== Writing container environment file ==="
    cat <<'ENVEOF' > /etc/app.env
    APP_TITLE=${var.project_name} (${var.environment})
    INSTANCE_ID=REPLACE_INSTANCE_ID
    DB_HOST=${aws_db_instance.main.address}
    DB_PORT=${aws_db_instance.main.port}
    DB_NAME=${var.db_name}
    DB_USER=${var.db_username}
    DB_PASSWORD=${var.db_password}
    PORT=${var.app_port}
    ENVEOF
    sed -i "s/REPLACE_INSTANCE_ID/$${INSTANCE_ID}/g" /etc/app.env
    chmod 600 /etc/app.env

    echo "=== Starting application container ==="
    docker rm -f webapp || true
    docker run -d \
      --name webapp \
      --restart unless-stopped \
      --env-file /etc/app.env \
      -p ${var.app_port}:${var.app_port} \
      "${var.container_image_uri}"

    echo "=== Bootstrap complete on $${INSTANCE_ID} ==="
  EOF
  )

  tag_specifications {
    resource_type = "instance"
    tags = {
      Name = "${local.name_prefix}-app-instance"
    }
  }

  lifecycle {
    create_before_destroy = true
  }
}

# -----------------------------------------------------------------------------
# Auto Scaling Group (min 1, desired 2, max 3 across 2 Private App Subnets)
# -----------------------------------------------------------------------------
resource "aws_autoscaling_group" "app" {
  name                      = "${local.name_prefix}-asg"
  min_size                  = var.asg_min_size
  desired_capacity          = var.asg_desired_capacity
  max_size                  = var.asg_max_size
  vpc_zone_identifier       = aws_subnet.private_app[*].id
  target_group_arns         = [aws_lb_target_group.app.arn]
  health_check_type         = "ELB"
  health_check_grace_period = 300

  launch_template {
    id      = aws_launch_template.app.id
    version = "$Latest"
  }

  instance_refresh {
    strategy = "Rolling"
    preferences {
      min_healthy_percentage = 50
    }
  }

  tag {
    key                 = "Name"
    value               = "${local.name_prefix}-asg-instance"
    propagate_at_launch = true
  }

  # Ensure NAT Gateway & route table associations exist before EC2 boots
  # (needed to install Docker & pull from ECR), and RDS is ready.
  depends_on = [
    aws_nat_gateway.main,
    aws_route_table_association.private_app,
    aws_db_instance.main,
  ]
}
