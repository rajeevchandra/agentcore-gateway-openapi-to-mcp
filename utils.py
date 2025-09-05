import json
import time
import base64
import boto3
from botocore.exceptions import ClientError

def create_agentcore_gateway_role(role_name: str):
    """
    Creates an IAM role that AgentCore Gateway will assume at runtime.
    The trust policy uses the Bedrock AgentCore service principal. Adjust if your region/service principal differs.
    Returns the full create_role response.
    """
    iam = boto3.client("iam")
    assume_role_policy = {
        "Version": "2012-10-17",
        "Statement": [{
            "Effect": "Allow",
            "Principal": {"Service": "bedrock-agentcore.amazonaws.com"},
            "Action": "sts:AssumeRole"
        }]
    }
    # Idempotent create-or-get
    try:
        role = iam.create_role(
            RoleName=role_name,
            AssumeRolePolicyDocument=json.dumps(assume_role_policy),
            Description="Role assumed by Amazon Bedrock AgentCore Gateway"
        )
    except ClientError as e:
        if e.response["Error"]["Code"] == "EntityAlreadyExists":
            role = {"Role": iam.get_role(RoleName=role_name)["Role"]}
        else:
            raise

    # Add an inline policy with the minimal set you need. Expand as required for your use case.
    policy_doc = {
        "Version": "2012-10-17",
        "Statement": [
            # Allow AgentCore Gateway to read OpenAPI doc from S3
            {"Effect": "Allow", "Action": ["s3:GetObject"], "Resource": "*"},
            # Allow control-plane interactions if needed
            {"Effect": "Allow", "Action": ["bedrock-agentcore-control:*"], "Resource": "*"}
        ]
    }
    iam.put_role_policy(
        RoleName=role_name,
        PolicyName="AgentCoreGatewayInlinePolicy",
        PolicyDocument=json.dumps(policy_doc)
    )
    return role

# --------------- Cognito helpers ---------------

def get_or_create_user_pool(cognito, user_pool_name: str) -> str:
    """Idempotently get or create a Cognito User Pool; return pool ID."""
    try:
        res = cognito.list_user_pools(MaxResults=60)
        for p in res.get("UserPools", []):
            if p.get("Name") == user_pool_name:
                return p["Id"]
    except ClientError:
        pass
    created = cognito.create_user_pool(PoolName=user_pool_name)
    return created["UserPool"]["Id"]

def get_or_create_resource_server(cognito, user_pool_id: str, resource_server_identifier: str, resource_server_name: str, scopes: list):
    """Create a resource server and scopes if it does not exist; return description."""
    try:
        res = cognito.describe_resource_server(
            UserPoolId=user_pool_id,
            Identifier=resource_server_identifier
        )
        return res["ResourceServer"]
    except ClientError as e:
        if e.response["Error"]["Code"] != "ResourceNotFoundException":
            raise
    return cognito.create_resource_server(
        UserPoolId=user_pool_id,
        Identifier=resource_server_identifier,
        Name=resource_server_name,
        Scopes=scopes
    )["ResourceServer"]

def get_or_create_m2m_client(cognito, user_pool_id: str, client_name: str, resource_server_identifier: str):
    """
    Create an app client with client_credentials flow enabled for M2M auth.
    Returns (client_id, client_secret).
    """
    # Try to find an existing client
    res = cognito.list_user_pool_clients(UserPoolId=user_pool_id, MaxResults=60)
    for c in res.get("UserPoolClients", []):
        desc = cognito.describe_user_pool_client(UserPoolId=user_pool_id, ClientId=c["ClientId"])
        if desc["UserPoolClient"]["ClientName"] == client_name:
            client_id = desc["UserPoolClient"]["ClientId"]
            # Secret can't be retrieved; if missing, create a new client
            if desc["UserPoolClient"].get("ClientSecret"):
                return client_id, desc["UserPoolClient"]["ClientSecret"]
            # If secret not visible, recreate a client with secret
            break

    # Create new client with client credentials flow
    created = cognito.create_user_pool_client(
        UserPoolId=user_pool_id,
        ClientName=client_name,
        GenerateSecret=True,
        AllowedOAuthFlows=["client_credentials"],
        AllowedOAuthScopes=[f"{resource_server_identifier}/gateway:read", f"{resource_server_identifier}/gateway:write"],
        AllowedOAuthFlowsUserPoolClient=True
    )
    return created["UserPoolClient"]["ClientId"], created["UserPoolClient"]["ClientSecret"]

def get_token(user_pool_id: str, client_id: str, client_secret: str, scope_str: str, region: str) -> dict:
    """
    Exchange client credentials for an access token from Cognito IdP.
    """
    import requests
    auth = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    url = f"https://cognito-idp.{region}.amazonaws.com/{user_pool_id}/oauth2/token"
    headers = {
        "Content-Type": "application/x-www-form-urlencoded",
        "Authorization": f"Basic {auth}"
    }
    data = {
        "grant_type": "client_credentials",
        "scope": scope_str
    }
    for i in range(12):
        r = requests.post(url, headers=headers, data=data, timeout=30)
        if r.status_code == 200:
            return r.json()
        time.sleep(5)
    r.raise_for_status()

def delete_gateway(gateway_client, gateway_id: str):
    """Delete the specified Gateway."""
    gateway_client.delete_gateway(gatewayIdentifier=gateway_id)
