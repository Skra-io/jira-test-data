import requests
import os
import time
from dotenv import load_dotenv
from requests.auth import HTTPBasicAuth

load_dotenv()

# Jira instance and authentication details
JIRA_URL = os.environ.get("JIRA_URL")
USERNAME = os.environ.get("JIRA_EMAIL")
API_TOKEN = os.environ.get("JIRA_API_TOKEN")

# Authentication setup
auth = HTTPBasicAuth(USERNAME, API_TOKEN)
headers = {"Accept": "application/json", "Content-Type": "application/json"}


def get_all(url, params=None):
    """Get all results from a paginated Jira API GET request."""
    start_at = 0
    results = []
    while True:
        if params:
            params["startAt"] = start_at
        else:
            params = {"startAt": start_at}
        response = requests.get(url, params=params, headers=headers, auth=auth)
        response = response.json()
        results.extend(response["values"])
        if response["isLast"]:
            break
        start_at += response["maxResults"]
    return results


def get_user():
    url = f"{JIRA_URL}/rest/api/3/user/search"
    params = {
        "query": USERNAME
    }
    response = requests.get(url, params=params, headers=headers, auth=auth)
    response = response.json()
    if len(response) < 1:
        raise RuntimeError("User not found")
    return response[0]


def get_projects(project_keys: list):
    url = f"{JIRA_URL}/rest/api/3/project/search"
    params = {"keys": project_keys}
    response = requests.get(url, params=params, headers=headers, auth=auth)
    projects = response.json()["values"]
    # Append boards
    for i, p in enumerate(projects):
        projects[i]["board"] = get_board(projects[i]["key"])
    return projects


def delete_project(project_key: str):
    url = f"{JIRA_URL}/rest/api/3/project/{project_key}"
    response = requests.delete(url, headers=headers, auth=auth)
    if response.status_code != 204:
        raise RuntimeError(f"Failed to delete project {project_key}: {response.json()}")


def get_project(project_key):
    """Get a project by key, returning None when it does not exist."""
    url = f"{JIRA_URL}/rest/api/3/project/{project_key}"
    response = requests.get(url, headers=headers, auth=auth)
    if response.status_code == 200:
        return response.json()
    if response.status_code == 404:
        return None
    raise RuntimeError(f"Failed to get project {project_key}: {response.json()}")


def get_board(project_key, retries=10, delay_seconds=2):
    """Get board for a project, retrying while Jira propagates newly created projects."""
    url = f"{JIRA_URL}/rest/agile/1.0/board"
    params = {"projectKeyOrId": project_key}
    last_error = None

    for attempt in range(retries + 1):
        response = requests.get(url, params=params, headers=headers, auth=auth)

        if response.status_code == 200:
            body = response.json()
            values = body.get("values", [])
            if values:
                return values[0]
            last_error = {"errorMessages": ["No board found yet for project"], "errors": {}}
        else:
            body = response.json()
            last_error = body

            # These errors can occur briefly right after project creation.
            transient_project_lookup_error = (
                response.status_code in [400, 404]
                and "No project could be found with key" in " ".join(body.get("errorMessages", []))
            )
            transient_platform_error = response.status_code in [429, 500, 502, 503, 504]
            if not transient_project_lookup_error and not transient_platform_error:
                raise RuntimeError(f"Failed to get board for project {project_key}: {body}")

        if attempt < retries:
            time.sleep(delay_seconds)

    raise RuntimeError(
        f"Failed to get board for project {project_key} after {retries + 1} attempts: {last_error}"
    )


def get_fields(search=None):
    """Get all defined fields or search by field name."""
    if search:
        url = f"{JIRA_URL}/rest/api/3/field/search"
        response = requests.get(
            url, params={"query": search}, headers=headers, auth=auth)
        # Paginated; assumes a small enough list of results we don't need to query pages
        return response.json()["values"]
    else:
        url = f"{JIRA_URL}/rest/api/3/field"
        response = requests.get(url, headers=headers, auth=auth)
        # Not paginated
        return response.json()


def create_custom_test_field(field_name, field_type):
    """
    Creates a custom field for testing purposes.
    See https://developer.atlassian.com/cloud/jira/platform/rest/v3/api-group-issue-fields/#api-rest-api-3-field-post
    for expected inputs and outputs (there are many options)
    """
    # First check if it already exists
    for f in get_fields(f"TEST {field_name}"):
        # Check for exact name match
        if f["name"] == f"TEST {field_name}":
            return f
    
    searcher_key = "textsearcher"
    if field_type == "datepicker":
        searcher_key = "daterange"
    if field_type == "datetime":
        searcher_key = "datetimerange"
    # Not yet using any other field types

    url = f"{JIRA_URL}/rest/api/3/field"
    payload = {
        "name": f"TEST {field_name}",
        "description": f"Custom {field_type} field for testing",
        "type": f"com.atlassian.jira.plugin.system.customfieldtypes:{field_type}",
        "searcherKey": f"com.atlassian.jira.plugin.system.customfieldtypes:{searcher_key}"
    }
    response = requests.post(url, json=payload, headers=headers, auth=auth)
    if response.status_code != 201:
        raise RuntimeError(f"Failed to create custom field {field_name}: {response.json()}")
    return response.json()


def get_default_field_context(field_id):
    url = f"{JIRA_URL}/rest/api/3/field/{field_id}/context"
    response = requests.get(url, headers=headers, auth=auth)
    for c in response.json()["values"]:
        if c["name"].startswith("Default"):
            return c
    raise RuntimeError("Could not find default field context")


def get_custom_field_context(field_id):
    """Return the "default" field context. Assume there is only 1 context set (which is the default)."""
    url = f"{JIRA_URL}/rest/api/3/field/{field_id}/context"
    response = requests.get(url, headers=headers, auth=auth)
    if response.status_code != 200:
        raise RuntimeError(f"Failed to get field context: {response.json()}")
    return response.json()["values"][0]


def get_issue_types_for_custom_field_context(field_id, context_id):
    """Get list of issue type IDs for a custom field context."""
    types = []
    url = f"{JIRA_URL}/rest/api/3/field/{field_id}/context/issuetypemapping"
    response = requests.get(url, headers=headers, auth=auth)
    if response.status_code != 200:
        raise RuntimeError(f"Failed to get field context: {response.json()}")
    for v in response.json()["values"]:
        if v["contextId"] == context_id and "issueTypeId" in v:
            types.append(v["issueTypeId"])
    return types


def get_field_configurations():
    """Fetches all field configurations in Jira."""
    url = f"{JIRA_URL}/rest/api/3/fieldconfiguration"
    response = requests.get(url, headers=headers, auth=auth)
    return response.json()


def get_issue_types():
    """Get all issue types (which the use has access too)."""
    url = f"{JIRA_URL}/rest/api/3/issuetype"
    response = requests.get(url, headers=headers, auth=auth)
    if response.status_code != 200:
        raise RuntimeError(f"Failed to get issue types: {response.json()}")
    return response.json()


def get_issue_type_schemes():
    """Get all issue types schemes. Only schemes used in 'classic' projects are returned."""
    url = f"{JIRA_URL}/rest/api/3/issuetype"
    response = requests.get(url, headers=headers, auth=auth)
    if response.status_code != 200:
        raise RuntimeError(f"Failed to get issue types: {response.json()}")
    return response.json()


def get_project_issue_types(project_id):
    url = f"{JIRA_URL}/rest/api/3/issuetype/project"
    response = requests.get(url, params={"projectId": project_id}, headers=headers, auth=auth)
    if response.status_code != 200:
        raise RuntimeError(f"Failed to get issue types for project {project_id}: {response.json()}")
    return response.json()


def add_issue_types_to_context(field_id, field_context_id, issue_type_ids):
    url = f"{JIRA_URL}/rest/api/3/field/{field_id}/context/{field_context_id}/issuetype"
    payload = {"issueTypeIds": issue_type_ids}
    response = requests.put(url, json=payload, headers=headers, auth=auth)
    if response.status_code in [200, 201, 204]:
        return True
    return False


# def get_issue_type_screen_schemes():
#     pass

# def remove_issue_type_screen_scheme_mapping(issue_type_screen_scheme_id, issue_type_id):
#     url = f"{JIRA_URL}/rest/api/3/issuetypescreenscheme/{issue_type_screen_scheme_id}/mapping/remove"
#     payload = {"issueTypeIds": [issue_type_id]}
#     response = requests.post(url, json=payload, headers=headers, auth=auth)
#     return response.status_code == 200 or response.status_code == 201

def add_field_to_default_screen(field_id):
    """Adds a field to the default tab in the default screen in Jira."""
    url = f"{JIRA_URL}/rest/api/3/screens/addToDefault/{field_id}"
    response = requests.post(url, headers=headers, auth=auth)
    if response.status_code in [200, 201]:
        return True
    else:
        msg = response.json()
        if "errorMessages" in msg.keys() and msg["errorMessages"][0].startswith(f"The field with id {field_id} already exists"):
            return True
        else:
            raise RuntimeError(f"Failed to add {field_id} to default screen: {response.json()}")


def get_screens(project_key):
    """Fetches project screens in Jira."""
    url = f"{JIRA_URL}/rest/api/3/screens"
    response = requests.get(
        url, params={"queryString": f"{project_key}: "}, headers=headers, auth=auth)
    return response.json()["values"]


def add_field_to_screen(screen_id, field_id):
    """Adds a field to a specified screen in Jira."""
    # First check it's not already there
    url = f"{JIRA_URL}/rest/api/3/field/{field_id}/screens"
    response = requests.get(url, headers=headers, auth=auth)
    # It's a paginated response but we're assuming a short list since we're querying a default setup
    for s in response.json()["values"]:
        if s["id"] == screen_id:
            return True

    # Get all screen tabs and add to each
    url = f"{JIRA_URL}/rest/api/3/screens/{screen_id}/tabs"
    response = requests.get(url, headers=headers, auth=auth)
    for t in response.json():
        url = f"{JIRA_URL}/rest/api/3/screens/{screen_id}/tabs/{t['id']}/fields"
        payload = {"fieldId": field_id}
        response = requests.post(url, json=payload, headers=headers, auth=auth)
        return response.status_code == 200 or response.status_code == 201


def add_field_to_all_screens(project, story_point_field_id):
    """Ensures Story Points field is visible on the project's 'Create Issue' screen."""
    for screen in get_screens(project["key"]):
        if not add_field_to_screen(screen["id"], story_point_field_id):
            raise RuntimeError(
                f"Failed to add Story Points field to screen {screen['name']}")
    # Ensure the field is available for the issue types we generate.
    issue_types_to_add = []
    for issue_type in get_project_issue_types(project["id"]):
        if issue_type["name"] in ["Story", "Bug", "Task"]:
            issue_types_to_add.append(issue_type["id"])
    if not issue_types_to_add:
        raise RuntimeError("Could not find Story/Bug/Task issue types")
    context = get_default_field_context(story_point_field_id)
    add_issue_types_to_context(story_point_field_id, context["id"], issue_types_to_add)


def get_default_priority_scheme():
    url = f"{JIRA_URL}/rest/api/3/priorityscheme"
    response = requests.get(url, headers=headers, auth=auth)
    if response.status_code != 200:
        raise RuntimeError(f"Failed to get priority schemes: {response.json()}")
    for s in response.json()["values"]:
        if s["isDefault"]:
            return s
    raise RuntimeError("Could not find default priority scheme")

def get_priorities():
    scheme = get_default_priority_scheme()
    url = f"{JIRA_URL}/rest/api/3/priorityscheme/{scheme['id']}/priorities"
    response = requests.get(url, headers=headers, auth=auth)
    if response.status_code != 200:
        raise RuntimeError(f"Failed to get priorities: {response.json()}")
    return response.json()["values"]

def create_project(project_key, project_name, leadAccountId, preexisting_projects, allow_existing_on_conflict=True, retries=10, delay_seconds=3):
    """Creates a new project in Jira with retries for transient duplicate conflicts."""
    for p in preexisting_projects:
        if p["key"] == project_key:
            return p

    if allow_existing_on_conflict:
        existing_project = get_project(project_key)
        if existing_project:
            existing_project["board"] = get_board(project_key)
            return existing_project

    url = f"{JIRA_URL}/rest/api/3/project"
    payload = {
        "key": project_key,
        "name": project_name,
        "projectTypeKey": "software",
        # Company-managed
        "projectTemplateKey": "com.pyxis.greenhopper.jira:gh-simplified-scrum-classic",
        "leadAccountId": leadAccountId
    }
    last_error = None
    for attempt in range(retries + 1):
        response = requests.post(url, json=payload, headers=headers, auth=auth)
        if response.status_code == 201:
            project = response.json()
            # Name isn't returned in the response
            project["name"] = project_name
            # Append board
            project["board"] = get_board(project_key)
            return project

        body = response.json()
        last_error = body
        errors = body.get("errors", {})

        # During refresh, Jira may still be processing project deletion and briefly report duplicates.
        project_name_conflict = "already exists" in str(errors.get("projectName", "")).lower()
        project_key_conflict = (
            "project key" in str(errors.get("projectKey", "")).lower()
            or "already exists" in str(errors.get("projectKey", "")).lower()
        )
        transient_conflict = response.status_code in [400, 409] and (project_name_conflict or project_key_conflict)

        if transient_conflict:
            if allow_existing_on_conflict:
                existing_project = get_project(project_key)
                if existing_project:
                    existing_project["board"] = get_board(project_key)
                    return existing_project
            if attempt < retries:
                time.sleep(delay_seconds)
                continue

        raise RuntimeError(f"Failed to create project {project_key}: {body}")

    raise RuntimeError(
        f"Failed to create project {project_key} after {retries + 1} attempts: {last_error}"
    )


def create_epic(project_key, epic_name):
    """Creates an epic in a project."""
    url = f"{JIRA_URL}/rest/api/3/issue"
    payload = {
        "fields": {
            "project": {"key": project_key},
            "summary": epic_name,
            "issuetype": {"name": "Epic"}
        }
    }
    response = requests.post(url, json=payload, headers=headers, auth=auth)
    if response.status_code != 201:
        raise RuntimeError(f"Failed to create epic: {response.json()}")
    return response.json()


def create_version(project_id, name, release_date, released):
    """Creates an version in a project."""
    # Reuse an existing version with the same name for idempotent reruns.
    versions_url = f"{JIRA_URL}/rest/api/3/project/{project_id}/versions"
    versions_response = requests.get(versions_url, headers=headers, auth=auth)
    if versions_response.status_code != 200:
        raise RuntimeError(f"Failed to get versions for project {project_id}: {versions_response.json()}")

    for version in versions_response.json():
        if version.get("name") == name:
            return version

    url = f"{JIRA_URL}/rest/api/3/version"
    payload = {
        "archived": False,
        "description": f"Release {name}",
        "name": name,
        "projectId": project_id,
        "releaseDate": release_date.strftime("%Y-%m-%d"),
        "released": released
    }
    response = requests.post(url, json=payload, headers=headers, auth=auth)
    if response.status_code != 201:
        # Handle create races where another worker/process created the same version.
        if response.status_code in [400, 409]:
            versions_response = requests.get(versions_url, headers=headers, auth=auth)
            if versions_response.status_code == 200:
                for version in versions_response.json():
                    if version.get("name") == name:
                        return version
        raise RuntimeError(f"Failed to create version: {response.json()}")
    return response.json()


def create_ticket(project, issuetype, epic_link, version, fix_version, priority, custom_fields: dict):
    """Creates a user story or bug linked to an epic."""
    summary = f"Sample {issuetype} - {project['name']}"
    description = f"This is a sample {issuetype} in {project['name']} for testing within a Jira environment."

    url = f"{JIRA_URL}/rest/api/3/issue"
    payload = {
        "fields": {
            "project": {"key": project['key']},
            "summary": summary,
            "description": {
                "content": [
                    {
                        "content": [
                            {
                                "text": description,
                                "type": "text"
                            }
                        ],
                        "type": "paragraph"
                    }
                ],
                "type": "doc",
                "version": 1
            },
            "issuetype": {"name": issuetype},
            "priority": {"id": priority["id"]}
        }
    }
    if epic_link:
        payload["fields"]["parent"] = {"key": epic_link}
    payload["fields"].update(custom_fields)
    if version:
        payload["fields"]["versions"] = [{"id": version["id"]}]
    if fix_version:
        payload["fields"]["fixVersions"] = [{"id": fix_version["id"]}]
    response = requests.post(url, json=payload, headers=headers, auth=auth)
    if response.status_code in [400, 409]:
        body = response.json()
        errors = body.get("errors", {})
        # Retry once without custom fields Jira says are not settable on the current screen/context.
        invalid_custom_fields = [
            field_id
            for field_id, message in errors.items()
            if field_id.startswith("customfield_") and "cannot be set" in str(message).lower()
        ]
        if invalid_custom_fields:
            for field_id in invalid_custom_fields:
                payload["fields"].pop(field_id, None)
            response = requests.post(url, json=payload, headers=headers, auth=auth)

    if response.status_code != 201:
        raise RuntimeError(f"Failed to create ticket: {response.json()}")
    ticket = response.json()
    return ticket


def update_ticket(issue_id_or_key, fields):
    """Update issue fields/values."""
    url = f"{JIRA_URL}/rest/api/3/issue/{issue_id_or_key}?notifyUsers=false&returnIssue=false"
    # overrideScreenSecurity=true and overrideEditableFlag=true parameters not allowed when connecting as a normal user over API
    payload = {"fields": fields}
    response = requests.put(url, json=payload, headers=headers, auth=auth)
    if response.status_code != 204:
        raise RuntimeError(f"Failed to update ticket {issue_id_or_key}: {response.json()}")
    return True


def get_ticket_transitions(ticket_key):
    url = f"{JIRA_URL}/rest/api/3/issue/{ticket_key}/transitions"
    response = requests.get(url, headers=headers, auth=auth)
    if response.status_code != 200:
        raise RuntimeError(f"Failed to get transitions for ticket {ticket_key}: {response.json()}")
    return response.json()["transitions"]


def transition_ticket(ticket_key, transition_id):
    url = f"{JIRA_URL}/rest/api/3/issue/{ticket_key}/transitions"
    payload = {"transition": {"id": transition_id}}
    # if issuetype == "Bug":
    #     payload["fields"] = {"resolution": {"name": "Fixed"}}
    response = requests.post(url, json=payload, headers=headers, auth=auth)
    if response.status_code not in [200, 204]:
        raise RuntimeError(f"Failed to transition ticket {ticket_key} with transition {transition_id}: {response.json()}")
    return True


def get_open_sprints(board_id):
    url = f"{JIRA_URL}/rest/agile/1.0/board/{board_id}/sprint"
    params = {"state": "future,active"}
    response = requests.get(url, params=params, headers=headers, auth=auth)
    # Paginated, but for simplicity we'll assume there's only 1 page of results
    return response.json()["values"]


def create_sprint(board_id, sprint_name, start_date, end_date):
    """Creates a sprint in a board."""
    url = f"{JIRA_URL}/rest/agile/1.0/sprint"
    payload = {
        "name": sprint_name,
        "originBoardId": board_id,
        "startDate": start_date.isoformat() + "Z",
        "endDate": end_date.isoformat() + "Z"
    }
    response = requests.post(url, json=payload, headers=headers, auth=auth)
    if response.status_code != 201:
        raise RuntimeError(f"Failed to create sprint {sprint_name}: {response.json()}")
    return response.json()


def add_issues_to_sprint(sprint_id, issue_ids):
    """
    Adds an issue to a sprint.
    Note, there is a hard limit of 50 issues per call enforced by the Jira API.
    """
    url = f"{JIRA_URL}/rest/agile/1.0/sprint/{sprint_id}/issue"
    payload = {"issues": issue_ids}
    response = requests.post(url, json=payload, headers=headers, auth=auth)
    if response.status_code != 204:
        raise RuntimeError(f"Failed to add issues to sprint {sprint_id}: {response.json()}")
    return True


def close_sprint(sprint_id):
    """
    Close a sprint. Set it Active first. 
    Note we aren't allowed to set the completeDate, it's auto set to the time this is called.
    """
    url = f"{JIRA_URL}/rest/agile/1.0/sprint/{sprint_id}"
    payload = {"state": "active"}
    response = requests.post(url, json=payload, headers=headers, auth=auth)
    if response.status_code != 200:
        raise RuntimeError(f"Failed to set sprint {sprint_id} to active: {response.json()}")

    url = f"{JIRA_URL}/rest/agile/1.0/sprint/{sprint_id}"
    payload = {"state": "closed"}
    response = requests.post(url, json=payload, headers=headers, auth=auth)
    if response.status_code != 200:
        raise RuntimeError(f"Failed to set sprint {sprint_id} to closed: {response.json()}")

    return True

