import datetime
import jira

# Setup
project_keys = ["PROJA", "PROJB", "PROJC"]

# Main process
for p in jira.get_projects(project_keys):
    board_id = p["board"]["id"]
    for s in jira.get_open_sprints(board_id):
        if "endDate" in s.keys():
            end = datetime.datetime.fromisoformat(s["endDate"].replace("Z", "+00:00"))
            if end < datetime.datetime.now(tz=datetime.timezone.utc):
                print(f"Closing sprint {s['name']} in project {p['key']}")
                jira.close_sprint(s["id"])
