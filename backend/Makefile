# AWS SAM build targets — one per Serverless function logical ID.
#
# Preferred: `sam build --use-container` from infra/sam/ (correct
# Amazon Linux wheels regardless of host OS).
# Dockerless alternative: run `sam build` (no container) on a Linux
# x86_64 host/CI runner with Python 3.12 — e.g. the
# .github/workflows/sam-build.yml GitHub Actions workflow. Do NOT run a
# containerless build on Windows/macOS: pip would fetch host-platform
# wheels that are incompatible with the Lambda runtime.
#
# boto3 is intentionally excluded: the Lambda Python runtime provides
# it. Only non-runtime deps (cryptography) are packaged.

build-ApiFunction:
	pip install --target "$(ARTIFACTS_DIR)" --no-deps .
	pip install --target "$(ARTIFACTS_DIR)" "cryptography>=42"

clean-ApiFunction:
	rm -rf "$(ARTIFACTS_DIR)"/*
