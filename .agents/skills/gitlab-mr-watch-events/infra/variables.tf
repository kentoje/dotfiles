variable "aws_region" {
  type        = string
  default     = "us-west-2"
  description = "AWS region for the GitLab MR webhook receiver stack."
}

variable "aws_profile" {
  type        = string
  default     = null
  description = "Optional AWS CLI profile used to deploy the stack (set via terraform.tfvars or TF_VAR_aws_profile)."
}

variable "name_prefix" {
  type        = string
  default     = "gitlab-mr-watcher"
  description = "Resource name prefix."
}

variable "team_tag" {
  type        = string
  default     = "engineering"
  description = "Team tag applied to AWS resources (set via terraform.tfvars or TF_VAR_team_tag)."
}

variable "secret_name" {
  type        = string
  description = "Secrets Manager secret name for the GitLab webhook signing token (set via terraform.tfvars or TF_VAR_secret_name)."
}

variable "allowed_projects" {
  type        = list(string)
  description = "GitLab project paths (path_with_namespace) accepted by the webhook receiver (set via terraform.tfvars or TF_VAR_allowed_projects)."
}
