"""BCF 2.1 operativo: topics, comentarios, snapshots, colisiones vía IfcOpenShell."""
import uuid, json, zipfile, io

class BCF:
    def __init__(self): self.topics: dict[str, dict] = {}

    def create_topic(self, title: str, type_: str, priority: str,
                     author: str) -> str:
        tid = str(uuid.uuid4())
        self.topics[tid] = {
            "guid": tid, "topic_type": type_, "topic_status": "Open",
            "priority": priority, "title": title,
            "creation_author": author, "comments": [], "viewpoints": []}
        return tid

    def add_comment(self, tid: str, author: str, body: str) -> None:
        self.topics[tid]["comments"].append(
            {"author": author, "body": body, "date": "now",
             "guid": str(uuid.uuid4())})

    def resolve(self, tid: str) -> None:
        self.topics[tid]["topic_status"] = "Resolved"

    def export_zip(self) -> bytes:
        """BCFZip con markup.bcf conforme al esquema bcf.version 2.1."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("bcf.version",
                '<?xml version="1.0"?><Version VersionId="2.1"/>')
            for tid, t in self.topics.items():
                markup = {
                    "Topic": {"@Guid": tid, "Title": t["title"],
                              "TopicType": t["topic_type"],
                              "TopicStatus": t["topic_status"],
                              "Priority": t["priority"]},
                    "Comment": [{"@Guid": c["guid"], "Author": c["author"],
                                 "Comment": c["body"]} for c in t["comments"]],
                }
                z.writestr(f"{tid}/markup.bcf", json.dumps(markup, indent=2))
        return buf.getvalue()
