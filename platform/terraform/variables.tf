variable "region" {
  description = "The account is pinned to Sydney by AWS's new sign-up flow."
  type        = string
  default     = "ap-southeast-2"
}

variable "profile" {
  description = "AWS CLI profile with the mulenet-cli keys."
  type        = string
  default     = "mulenet"
}

variable "project" {
  type    = string
  default = "mulenet"
}

variable "raw_retention_days" {
  description = "Days before raw/ and quarantine/ objects are deleted."
  type        = number
  default     = 30
}
