# GitOps Platform on AWS EKS

A small web app that is built, tested, shipped and deployed automatically. The AWS network and Kubernetes cluster are built with Terraform. GitHub Actions tests the app and pushes its Docker image to AWS ECR with OIDC, with no stored password. ArgoCD keeps the cluster matching what is written in the repository.

I built this to learn how real platform teams ship software. This README explains every step in plain language so you can follow it, or rebuild it yourself.

## Contents

1. [What this project shows](#what-this-project-shows)
2. [How it works](#how-it-works)
3. [Tools used](#tools-used)
4. [Repository layout](#repository-layout)
5. [Step-by-step build](#step-by-step-build)
6. [Tearing everything down](#tearing-everything-down)
7. [Problems I hit and how I fixed them](#problems-i-hit-and-how-i-fixed-them)
8. [Cost](#cost)
9. [What is not done yet](#what-is-not-done-yet)
10. [Screenshots](#screenshots)

---

## What this project shows

- **Infrastructure as code:** a network (VPC) and a Kubernetes cluster (EKS) built from Terraform files, with the Terraform record (state) kept in S3 and locked so two runs cannot clash.
- **A safe CI pipeline:** every push runs automated tests. Images are pushed to AWS using short-lived OIDC credentials, so there is no AWS password or key saved in GitHub.
- **GitOps deployment:** ArgoCD watches this repository and makes the cluster match it. Deploying and rolling back are both Git operations.
- **Debugging skills:** the [problems section](#problems-i-hit-and-how-i-fixed-them) lists real errors I hit and how I found the cause.

---

## How it works

```mermaid
flowchart LR
  Dev["Developer"] -->|"git push"| GH["GitHub repository"]
  GH --> CI["GitHub Actions: test, build image"]
  CI -->|"asks for temporary credentials (OIDC)"| IAM["AWS IAM role"]
  CI -->|"push image"| ECR["Amazon ECR"]
  GH -->|"ArgoCD watches the k8s folder"| Argo["ArgoCD inside the cluster"]
  Argo -->|"sync"| App["gitops-app pods on EKS"]
  ECR -->|"nodes pull the image"| App
  TF["Terraform"] -->|"builds"| Infra["VPC and EKS cluster"]
  Infra --- App
```

In words:

1. I push code to GitHub.
2. GitHub Actions starts, runs the tests, and if they pass, builds a Docker image.
3. The workflow proves its identity to AWS with a signed token from GitHub (OIDC). AWS checks it and hands back temporary credentials. The workflow uses them to push the image to ECR.
4. The Kubernetes files in the `k8s/` folder describe how the app should run. ArgoCD, running inside the cluster, compares them with what is actually running and fixes any difference.
5. If someone changes the cluster by hand, ArgoCD changes it back (self-heal). To roll back, I run `git revert`.

---

## Tools used

| Tool | What it does here |
| --- | --- |
| Terraform | Builds the AWS network, cluster, image registry and IAM role from code |
| AWS EKS | Managed Kubernetes cluster that runs the app |
| AWS ECR | Private storage for the Docker image |
| AWS S3 | Stores Terraform's state file, with versioning and encryption |
| Docker | Packages the app into an image |
| GitHub Actions | Runs tests and builds the image on every push |
| AWS IAM + OIDC | Lets GitHub Actions log in to AWS without stored keys |
| ArgoCD | Keeps the cluster in sync with this repository |
| Python (Flask) + pytest | The small demo app and its tests |

---

## Repository layout

```
.
├── .github/workflows/ci.yml   # the CI pipeline (tests, build, push)
├── app/                       # the Flask app, its tests and its Dockerfile
├── k8s/                       # Kubernetes files that ArgoCD deploys
├── argocd/application.yaml    # tells ArgoCD what to watch and where to deploy
├── bootstrap/                 # Terraform: the S3 bucket for Terraform state (run once)
├── ecr/                       # Terraform: the image registry
├── ci-access/                 # Terraform: the OIDC provider and role for GitHub Actions
└── envs/dev/                  # Terraform: the VPC and EKS cluster
```

Each Terraform folder is separate on purpose, so I can destroy the expensive cluster every session without touching the other Terraform folders.

---

## Step-by-step build

### Step 1: Install the tools

In the Ubuntu terminal:

```bash
sudo apt update && sudo apt install -y git unzip curl jq
sudo snap install terraform --classic
sudo snap install aws-cli --classic
curl -LO "https://dl.k8s.io/release/$(curl -L -s https://dl.k8s.io/release/stable.txt)/bin/linux/amd64/kubectl"
sudo install -o root -g root -m 0755 kubectl /usr/local/bin/kubectl
rm kubectl
```

Install **Docker Desktop** on Windows, then turn on its WSL integration for Ubuntu (Settings, Resources, WSL integration). Check everything works:

```bash
git --version
terraform -version      # needs 1.10 or newer
aws --version
kubectl version --client
docker run hello-world
```

Why: programs installed on Windows are not visible inside Ubuntu, so each tool must be installed in Ubuntu itself.

### Step 2: Set up AWS credentials in Ubuntu

Terraform and the AWS CLI need credentials to create things in your AWS account.

1. Use an **IAM user**, not the root account.
2. The user needs permission to create what this project builds: a VPC, an EKS cluster, an ECR repository, IAM roles and an S3 bucket. In a personal learning account it is common to give the user broad permissions. In a real team you would grant much less.
3. Create an **access key** for that user (IAM, Users, the user, Security credentials, Create access key, Command Line Interface). Copy both values. The secret is shown only once.
4. In the terminal:

```bash
aws configure
```

Enter the access key, the secret, the region `us-east-1`, and the format `json`. Then check:

```bash
aws sts get-caller-identity
```

You should see your 12-digit account number and the name of your IAM user. These credentials stay on your computer, in a hidden folder in Ubuntu. They are never put in any file in this repository.

### Step 3: Get the code

```bash
git clone https://github.com/rukkylatunde2001/gitops-eks-terraform-platform.git
cd gitops-eks-terraform-platform
```

### Step 4: Create the place where Terraform stores its state

Terraform keeps a record of everything it builds, called the **state**. Storing it in S3 lets every machine share it. The bucket must exist before Terraform can store anything in it, so it is created by a small folder that keeps its own state on your computer.

```bash
cd bootstrap
terraform init
terraform apply
```

Type `yes`. When it finishes, copy the `state_bucket` value it prints (it looks like `tfstate-123456789012`). Then open `backend.tf` in each of `envs/dev/`, `ecr/` and `ci-access/` and set `bucket` to that name. Each file has its own `key`, which is the file path inside the bucket. Do not make them the same.

Locking works through `use_lockfile = true`, which needs Terraform 1.10 or newer. If two runs start at once, the second one waits or fails instead of corrupting the state.

### Step 5: Create the image registry

```bash
cd ../ecr
terraform init
terraform apply
```

This creates a private ECR repository called `gitops-app`. Tags are set to `IMMUTABLE`, so once `v1` is pushed it can never be overwritten, and a tag always points to the same code. Every push is scanned for known vulnerabilities, and old images are deleted automatically (the last 10 are kept).

### Step 6: Build the app image and push it

```bash
cd ../app
docker build -t gitops-app:v1 .
docker run -d --name demo -p 8080:8080 gitops-app:v1
curl localhost:8080
curl localhost:8080/health
docker rm -f demo
```

The first `curl` shows a JSON message with the version. The second shows `{"status":"ok"}`. The `/health` page is what Kubernetes will check to decide whether the app is ready.

Now push it. Replace `YOUR_ACCOUNT_ID` with your 12-digit AWS account number (`aws sts get-caller-identity --query Account --output text` prints it). Use a variable so the lines stay short:

```bash
REGISTRY=YOUR_ACCOUNT_ID.dkr.ecr.us-east-1.amazonaws.com
aws ecr get-login-password --region us-east-1 | docker login --username AWS --password-stdin $REGISTRY
docker tag gitops-app:v1 $REGISTRY/gitops-app:v1
docker push $REGISTRY/gitops-app:v1
```

Confirm the tag is there:

```bash
aws ecr describe-images --repository-name gitops-app --region us-east-1 --no-cli-pager \
  --query "imageDetails[].{tags:imageTags,pushed:imagePushedAt}"
```

You should see an entry with `"tags": ["v1"]`.

### Step 7: Build the network and the cluster

This is the step that costs money. It takes 15 to 20 minutes.

```bash
cd ../envs/dev
terraform init
terraform plan
terraform apply
```

The plan shows about 54 resources. It uses two community modules, one for the VPC and one for EKS, because hand-writing them takes hundreds of lines. What gets built:

- A **VPC** (your own private network) with two public and two private subnets.
- A **NAT gateway**, so machines in the private subnets can reach the internet without being reachable from it. One shared gateway is used to save money.
- An **EKS cluster** and a **node group** of two `t3.small` machines in the private subnets.
- The **IAM roles** the cluster and nodes need. The module creates these for you. The node role includes read access to ECR, which is why the cluster can pull your image.

Before you apply, check that the Kubernetes version in `variables.tf` is supported:

```bash
aws eks describe-cluster-versions --region us-east-1 \
  --query "clusterVersions[?status=='STANDARD_SUPPORT'].clusterVersion"
```

I use `t3.small` because my AWS account only allows free-tier-eligible instance types. If yours allows more, a larger type gives the cluster more room.

### Step 8: Connect to the cluster

```bash
aws eks update-kubeconfig --region us-east-1 --name gitops-platform-dev
kubectl get nodes
```

The first command saves the cluster's address and login method into `~/.kube/config`. Run it again every time you rebuild the cluster, because a rebuilt cluster has a new address. You want to see two nodes with status `Ready`.

### Step 9: Understand the Kubernetes files

The `k8s/` folder has two files:

- `deployment.yaml` says: run 2 copies of the image, give each a health check on `/health`, and limit how much CPU and memory each may use. During an update Kubernetes starts new pods first and removes old ones only after the new ones are ready, so a bad version cannot take the app down.
- `service.yaml` gives the pods one stable internal address, and sends traffic only to pods whose labels match.

Open `k8s/deployment.yaml` and make sure the `image:` line uses your account number:

```
YOUR_ACCOUNT_ID.dkr.ecr.us-east-1.amazonaws.com/gitops-app:v1
```

In the GitOps flow you do not apply these files yourself. ArgoCD does it in Step 14.

### Step 10: Add automated tests (the first part of the pipeline)

The app has tests in `app/test_app.py`. Try them on your computer first:

```bash
cd app
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt pytest
python -m pytest -q
deactivate
```

You should see `2 passed`. Then look at `.github/workflows/ci.yml`. Its `unit-tests` job checks out the code, installs Python and the dependencies, and runs the same tests on a fresh GitHub machine for every push and pull request. A failing test turns the run red and stops the later jobs, so a broken change cannot reach the registry. Push a commit and watch it in the **Actions** tab.

### Step 11: Let GitHub Actions push to AWS without a stored password

The pipeline needs permission to push to ECR. Instead of saving an AWS key in GitHub, it uses **OIDC**: GitHub gives each run a short-lived signed token that says which repository and branch it comes from. AWS has a rule that trusts tokens only from this repository's `main` branch, and trades such a token for temporary credentials that expire in about an hour.

You need three things in AWS, and the `ci-access/` Terraform folder creates them:

1. an **OIDC provider** that tells AWS to trust GitHub's tokens,
2. an **IAM role** with a trust rule limited to this repository and branch,
3. a **permissions policy** that lets the role push images to this one repository and do nothing else.

Create `ci-access/terraform.tfvars` (it is ignored by Git). Replace `OWNER` with your GitHub username and `REPO` with the repository name:

```hcl
github_repo = "OWNER/REPO"
```

Then check the value. GitHub's newer tokens include numeric IDs, so the real subject can look like `repo:OWNER@123456/REPO@7890123:ref:refs/heads/main`. This happened in my account. Find your IDs:

```bash
curl -s https://api.github.com/repos/OWNER/REPO | jq '{repo_id: .id, owner_id: .owner.id}'
```

If the plain value fails later with `Not authorized to perform sts:AssumeRoleWithWebIdentity`, set `github_repo = "OWNER@OWNER_ID/REPO@REPO_ID"` and apply again. AWS compares the text exactly, including capital letters.

```bash
cd ci-access
terraform init
terraform plan      # expect 3 to add
terraform apply
```

Then, on GitHub, open **Settings, Secrets and variables, Actions, Variables** and create two repository variables:

| Name | Value |
| --- | --- |
| `AWS_ACCOUNT_ID` | your 12-digit account number |
| `DEPLOY_ENABLED` | `true` |

An account number is not a secret, so these are variables, not secrets. `DEPLOY_ENABLED` is a switch: when AWS is torn down, I delete or change it so the AWS jobs are skipped and the pipeline stays green.

Push a commit. The `build-and-push` job should run after the tests, print an `assumed-role/github-actions-ecr-push` identity, and push an image tagged with the first 7 characters of the commit ID. Confirm it with the `describe-images` command from Step 6.

### Step 12: Install ArgoCD

```bash
kubectl create namespace argocd
kubectl apply -n argocd --server-side --force-conflicts \
  -f https://raw.githubusercontent.com/argoproj/argo-cd/stable/manifests/install.yaml
kubectl get pods -n argocd
```

A namespace is a folder inside the cluster that keeps ArgoCD's parts separate from yours. `--server-side` is needed because one of ArgoCD's definitions is too large for the normal method. Wait until about 7 pods are `Running` and `READY 1/1`.

### Step 13: Open the ArgoCD web page

Get the generated admin password:

```bash
kubectl -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath="{.data.password}" | base64 -d; echo
```

Open a tunnel to the web page. It keeps running, so leave this window open and use another for other commands:

```bash
kubectl port-forward svc/argocd-server -n argocd 8081:443
```

Browse to `https://localhost:8081`. Your browser will warn about the certificate because ArgoCD uses a self-signed one. Accept it, then log in with the username `admin` and the password above. If the page stops loading later, the tunnel window was closed, so start it again.

### Step 14: Tell ArgoCD what to deploy

`argocd/application.yaml` is a short file that says: watch the `k8s/` folder on the `main` branch of this repository, and keep the cluster running exactly that, in a namespace called `demo`:

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: gitops-app
  namespace: argocd
spec:
  project: default
  source:
    repoURL: https://github.com/rukkylatunde2001/gitops-eks-terraform-platform.git
    targetRevision: main
    path: k8s
  destination:
    server: https://kubernetes.default.svc
    namespace: demo
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
    syncOptions:
      - CreateNamespace=true
```

`automated` syncs without a button click. `prune` deletes things you remove from Git. `selfHeal` undoes manual changes. `CreateNamespace` creates `demo`. The repository is public, so ArgoCD needs no password to read it. Apply it once:

```bash
kubectl apply -f argocd/application.yaml
kubectl get applications -n argocd
kubectl get pods -n demo
```

In the web page a tile appears for `gitops-app`. Within a minute or two it shows **Synced** and **Healthy**, with a tree of the Deployment, the pods and the Service.

To see the app itself:

```bash
kubectl port-forward svc/gitops-app -n demo 8080:80
curl localhost:8080
```

### Step 15: Try GitOps for yourself

1. **Change the cluster by changing Git.** Edit `replicas: 2` to `replicas: 3` in `k8s/deployment.yaml`, then commit and push. Without touching `kubectl`, a third pod appears within about 3 minutes (press Refresh on the tile to skip the wait).
2. **Watch self-heal work.** Run `kubectl scale deployment gitops-app -n demo --replicas=1`. ArgoCD notices and puts it back to 3 within seconds, because Git says 3.
3. **Roll back with Git.** Run `git revert <commit-id> --no-edit` and push. The cluster returns to 2 pods, and the rollback has an author, a time and a message in the history.

---

## Tearing everything down

Destroy in this order, because the folders depend on each other. The state bucket goes last since every other folder keeps its state in it.

```bash
cd envs/dev    && terraform init -reconfigure && terraform destroy
cd ../../ci-access && terraform init -reconfigure && terraform destroy
cd ../ecr      && terraform init -reconfigure && terraform destroy
cd ../bootstrap && terraform destroy
```

Check that nothing is still running or billing:

```bash
aws eks list-clusters --region us-east-1 --no-cli-pager
aws s3 ls
aws ecr describe-repositories --region us-east-1 --no-cli-pager
aws iam list-open-id-connect-providers --no-cli-pager
aws ec2 describe-nat-gateways --region us-east-1 --filter Name=state,Values=available --no-cli-pager \
  --query "NatGateways[].NatGatewayId"
aws ec2 describe-addresses --region us-east-1 --no-cli-pager --query "Addresses[].PublicIp"
```

Everything should come back empty. If a destroy hangs on the VPC, a load balancer or network interface created outside Terraform is probably still attached: delete it in the console and run the destroy again. After tearing AWS down, delete the `DEPLOY_ENABLED` variable on GitHub so pushes only run the tests.

---

## Problems I hit and how I fixed them

| What happened | Cause | Fix |
| --- | --- | --- |
| The node group failed to create, with a "not eligible for Free Tier" error | My AWS account only allows free-tier instance types, and I had chosen `t3.medium` | Listed allowed types with `aws ec2 describe-instance-types --filters Name=free-tier-eligible,Values=true` and switched to `t3.small` |
| `invalid AWS Region: var.region` | I had written `"var.region"` in quotes, which makes it plain text instead of a variable | Removed the quotes (or used a plain region name) |
| A warning that `dynamodb_table` is deprecated | Newer Terraform locks state in S3 itself | Switched to `use_lockfile = true` and ran `terraform init -reconfigure` |
| `Backend initialization required` | The backend settings had changed since the last `init` | `terraform init -reconfigure` |
| `docker push` failed with `no such host` | A short DNS failure inside Docker Desktop | Retried (finished layers are skipped), restarted Docker Desktop, set DNS servers |
| `docker tag` said it needs 2 arguments | A long command wrapped when pasted and split into two lines | Used a shell variable to keep each line short |
| GitHub Actions could not log in to AWS: `Not authorized to perform sts:AssumeRoleWithWebIdentity` | The trust rule did not match the token. The real subject contained numeric IDs I did not expect | Read what AWS actually received in CloudTrail (Event history, `AssumeRoleWithWebIdentity`) and put those IDs in the trust rule |
| `git push` was rejected and Git said the branches had diverged | I had edited the same file on github.com and on my computer | Ran `git pull --rebase`, and now edit in only one place |
| The ArgoCD web page stopped loading | The port-forward window had been closed | Started the `kubectl port-forward` again |
| The workflow file was rejected | Wrong indentation in YAML | Fixed the spacing, and installed the YAML extension in VS Code |

The method that solved most of these: read the exact error, find which layer it comes from (code, network, permissions or settings), change one thing, and check again. For the AWS login failure, the key move was looking at AWS's own record of the failed attempt instead of guessing.

---
