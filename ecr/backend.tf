terraform {
  backend "s3" {
    bucket         = "tfstate-699092321000"   
    key            = "ecr/terraform.tfstate"  
    region         = "us-east-1"
    use_lockfile = true
    encrypt        = true
  }
}