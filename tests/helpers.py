import json
import uuid


def claims(role, queue="", sub=None, email=None):
    sub = sub or str(uuid.uuid4())
    return {"sub": sub, "email": email or f"{sub[:6]}@example.com", "cognito:groups": role, "custom:queue": queue}


def event(method, resource, who, body=None, path=None, query=None):
    return {
        "httpMethod": method,
        "resource": resource,
        "pathParameters": path,
        "queryStringParameters": query,
        "body": json.dumps(body) if body is not None else None,
        "requestContext": {"requestId": "req-1", "authorizer": {"claims": who}},
    }


def call(handler, *args, **kwargs):
    resp = handler.lambda_handler(event(*args, **kwargs), None)
    return resp["statusCode"], json.loads(resp["body"]), resp


EMPLOYEE = "Employees"
AGENT = "Agents"
ADMIN = "Admins"
VALID_TICKET = {"title": "Laptop will not boot", "description": "Black screen after update", "queue": "HARDWARE", "priority": "HIGH"}
