output "alb_dns_name" {
  description = "DNS name of the public Application Load Balancer."
  value       = aws_lb.main.dns_name
}

output "alb_url" {
  description = "Live HTTP URL for the Three-Tier Web Application."
  value       = "http://${aws_lb.main.dns_name}"
}

output "health_check_url" {
  description = "ALB health check endpoint URL."
  value       = "http://${aws_lb.main.dns_name}/health"
}

output "rds_endpoint" {
  description = "RDS PostgreSQL endpoint (hostname:port)."
  value       = aws_db_instance.main.endpoint
}

output "rds_address" {
  description = "RDS PostgreSQL hostname."
  value       = aws_db_instance.main.address
}

output "vpc_id" {
  description = "ID of the created VPC."
  value       = aws_vpc.main.id
}

output "asg_name" {
  description = "Name of the EC2 Auto Scaling Group."
  value       = aws_autoscaling_group.app.name
}
