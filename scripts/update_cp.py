import os, sys, boto3

REGION = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
NAME   = os.environ.get("CP_NAME", "NasaApiKeyProvider")
KEY    = os.environ.get("NASA_API_KEY")

if not KEY:
    sys.exit("Set NASA_API_KEY first.")

acps = boto3.client("bedrock-agentcore-control", region_name=REGION)
acps.update_api_key_credential_provider(name=NAME, apiKey=KEY)
print(f"Updated API key for provider '{NAME}'.")
