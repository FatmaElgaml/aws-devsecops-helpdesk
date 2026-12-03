"""DynamoDB access for the single-table design (Section 5.1).

Repository interface (also implemented in tests/fakes.py):
  put_ticket, get_ticket_bundle, query_owner, query_queue, update_ticket,
  add_comment, add_file, put_audit
"""
from .errors import Conflict


class DynamoRepo:
    def __init__(self, table_name):
        import boto3
        from boto3.dynamodb.conditions import Attr, Key

        resource = boto3.resource("dynamodb")
        self.table_name = table_name
        self.table = resource.Table(table_name)
        self.client = resource.meta.client  # accepts plain Python types
        self._Key, self._Attr = Key, Attr

    # -- writes (each ticket change and its audit event go in one transaction) ----------
    def _transact(self, items):
        from botocore.exceptions import ClientError

        try:
            self.client.transact_write_items(TransactItems=items)
        except ClientError as err:
            if err.response["Error"]["Code"] in ("TransactionCanceledException", "ConditionalCheckFailedException"):
                raise Conflict("The ticket changed in the meantime")
            raise

    def _put(self, item, unique=False):
        op = {"TableName": self.table_name, "Item": item}
        if unique:
            op["ConditionExpression"] = "attribute_not_exists(PK) AND attribute_not_exists(SK)"
        return {"Put": op}

    def put_ticket(self, ticket, audit):
        self._transact([self._put(ticket, unique=True), self._put(audit, unique=True)])

    def add_comment(self, comment, audit):
        self._transact([self._put(comment, unique=True), self._put(audit, unique=True)])

    def add_file(self, file_item, audit):
        self._transact([self._put(file_item, unique=True), self._put(audit, unique=True)])

    def put_audit(self, audit):
        self.table.put_item(Item=audit)

    def update_ticket(self, ticket_id, expected_status, updates, audit):
        names = {"#st": "status"}
        values = {":exp": expected_status}
        sets = []
        for i, (field, value) in enumerate(updates.items()):
            names[f"#f{i}"] = field
            values[f":v{i}"] = value
            sets.append(f"#f{i} = :v{i}")
        update = {
            "TableName": self.table_name,
            "Key": {"PK": f"TICKET#{ticket_id}", "SK": "META"},
            "UpdateExpression": "SET " + ", ".join(sets),
            "ConditionExpression": "#st = :exp",  # fails if someone else changed it: 409
            "ExpressionAttributeNames": names,
            "ExpressionAttributeValues": values,
        }
        self._transact([{"Update": update}, self._put(audit, unique=True)])

    # -- reads ------------------------------------------------------------------------------
    def get_ticket_bundle(self, ticket_id):
        """AP1: one query returns the ticket, its comments and its file records."""
        result = self.table.query(KeyConditionExpression=self._Key("PK").eq(f"TICKET#{ticket_id}"))
        meta, comments, files = None, [], []
        for item in result["Items"]:
            sk = item["SK"]
            if sk == "META":
                meta = item
            elif sk.startswith("COMMENT#"):
                comments.append(item)
            elif sk.startswith("FILE#"):
                files.append(item)
        return meta, comments, files

    def query_owner(self, sub, status, limit, start_key):
        """AP2: my tickets, newest first (GSI2)."""
        kwargs = {
            "IndexName": "GSI2",
            "KeyConditionExpression": self._Key("GSI2PK").eq(f"OWNER#{sub}"),
            "ScanIndexForward": False,
            "Limit": limit,
        }
        if status:
            kwargs["FilterExpression"] = self._Attr("status").eq(status)
        if start_key:
            kwargs["ExclusiveStartKey"] = start_key
        result = self.table.query(**kwargs)
        return result["Items"], result.get("LastEvaluatedKey")

    def query_queue(self, queue, status, limit, start_key):
        """AP3/AP4: one queue, optionally one status (GSI1)."""
        condition = self._Key("GSI1PK").eq(f"QUEUE#{queue}")
        if status:
            condition = condition & self._Key("GSI1SK").begins_with(f"{status}#")
        kwargs = {
            "IndexName": "GSI1",
            "KeyConditionExpression": condition,
            "ScanIndexForward": False,
            "Limit": limit,
        }
        if start_key:
            kwargs["ExclusiveStartKey"] = start_key
        result = self.table.query(**kwargs)
        return result["Items"], result.get("LastEvaluatedKey")
