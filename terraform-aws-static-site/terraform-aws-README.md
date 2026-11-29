# AWS static-site lab with Terraform

This independent learning project provisioned a private S3 bucket and served a static page from CloudFront. Origin Access Control and a bucket policy scoped to the distribution let CloudFront read the objects while the bucket blocked public access. I reviewed the plan and verified the HTTPS response after deployment.

The checked-in files show the infrastructure pattern. State, account identifiers, past output URLs and console captures are kept out of the current tree. Cloud resources can incur charges. Review any plan and your AWS account’s pricing before applying it.
