output "webhook_url" {
  value       = "${aws_apigatewayv2_api.webhook.api_endpoint}/webhook"
  description = "Dedicated HTTPS endpoint to register in GitLab project webhooks."
}

output "sns_topic_arn" {
  value       = aws_sns_topic.mr_events.arn
  description = "SNS topic ARN where verified GitLab MR events are published."
}

output "audit_queue_url" {
  value       = aws_sqs_queue.audit.id
  description = "Durable audit SQS queue URL subscribed to all accepted events."
}

output "secret_name" {
  value       = aws_secretsmanager_secret.webhook_secret.name
  description = "Secrets Manager secret name storing the GitLab webhook token."
}

output "secret_arn" {
  value       = aws_secretsmanager_secret.webhook_secret.arn
  description = "Secrets Manager secret ARN."
}

output "lambda_function_name" {
  value       = aws_lambda_function.receiver.function_name
  description = "Webhook receiver Lambda function name."
}
