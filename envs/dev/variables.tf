variable "region" {
  type    = string
  default = "us-east-1"
}

variable "project" {
  type    = string
  default = "gitops-platform"
}

variable "environment" {
  type    = string
  default = "dev"
}

variable "cluster_version" {
  type        = string
  description = "Kubernetes version. Check supported versions with the AWS CLI command in the guide."
  default     = "1.33"
}