import argparse, sys
import random
import datetime
import concurrent.futures
import threading

import jira

# Configuration
num_projects = 3
num_sprints = 26
num_issues_per_sprint = 10

DEFAULT_PROJECTS = [
    ("PROJA", "Project A - SaaS Platform"),
    ("PROJB", "Project B - Data Pipelines"),
    ("PROJC", "Project C - Legacy Monolith"),
    ("PROJD", "Project D - Mobile App"),
    ("PROJE", "Project E - Integrations"),
    ("PROJF", "Project F - Internal Tooling"),
]

PROJECT_PROFILES = [
    {
        "name": "steady_scrum",
        "issue_type_weights": {"Story": 70, "Bug": 20, "Task": 10},
        "close_rate": 0.88,
        "missing_story_points_rate": 0.08,
        "missing_resolution_date_rate": 0.05,
        "late_resolution_rate": 0.15,
        "late_resolution_max_days": 4,
        "backlog_rate": 0.10,
        "orphan_issue_rate": 0.05,
        "fix_version_rate": 0.90,
        "previous_version_bug_rate": 0.50,
        "release_probability": 0.95,
        "leave_sprint_open_rate": 0.0,
        "skip_done_transition_rate": 0.0,
        "sprint_length_weeks": 2,
        "version_major": 1,
        "story_points": [1, 2, 3, 5, 8, 13],
        "epic_count_range": (4, 6),
    },
    {
        "name": "bug_burst",
        "issue_type_weights": {"Story": 35, "Bug": 55, "Task": 10},
        "close_rate": 0.62,
        "missing_story_points_rate": 0.35,
        "missing_resolution_date_rate": 0.20,
        "late_resolution_rate": 0.55,
        "late_resolution_max_days": 21,
        "backlog_rate": 0.28,
        "orphan_issue_rate": 0.22,
        "fix_version_rate": 0.65,
        "previous_version_bug_rate": 0.80,
        "release_probability": 0.75,
        "leave_sprint_open_rate": 0.08,
        "skip_done_transition_rate": 0.05,
        "sprint_length_weeks": 2,
        "version_major": 2,
        "story_points": [1, 2, 3, 5, 8, 13, 21],
        "epic_count_range": (2, 4),
    },
    {
        "name": "legacy_chaos",
        "issue_type_weights": {"Story": 20, "Bug": 45, "Task": 35},
        "close_rate": 0.48,
        "missing_story_points_rate": 0.58,
        "missing_resolution_date_rate": 0.35,
        "late_resolution_rate": 0.65,
        "late_resolution_max_days": 45,
        "backlog_rate": 0.42,
        "orphan_issue_rate": 0.40,
        "fix_version_rate": 0.45,
        "previous_version_bug_rate": 0.90,
        "release_probability": 0.55,
        "leave_sprint_open_rate": 0.25,
        "skip_done_transition_rate": 0.12,
        "sprint_length_weeks": 3,
        "version_major": 3,
        "story_points": [1, 2, 3, 5, 8, 13, 21, 34],
        "epic_count_range": (0, 2),
    },
    {
        "name": "feature_factory",
        "issue_type_weights": {"Story": 82, "Bug": 8, "Task": 10},
        "close_rate": 0.78,
        "missing_story_points_rate": 0.12,
        "missing_resolution_date_rate": 0.10,
        "late_resolution_rate": 0.25,
        "late_resolution_max_days": 10,
        "backlog_rate": 0.18,
        "orphan_issue_rate": 0.12,
        "fix_version_rate": 0.88,
        "previous_version_bug_rate": 0.40,
        "release_probability": 0.92,
        "leave_sprint_open_rate": 0.03,
        "skip_done_transition_rate": 0.02,
        "sprint_length_weeks": 1,
        "version_major": 4,
        "story_points": [1, 2, 3, 5, 8, 13],
        "epic_count_range": (5, 8),
    },
]

arg_parser = argparse.ArgumentParser()
arg_parser.add_argument("--refresh", action=argparse.BooleanOptionalAction,
                        help="Delete existing data and overwrite")
arg_parser.add_argument("--projects", type=int, default=num_projects)
arg_parser.add_argument("--sprints", type=int, default=num_sprints)
arg_parser.add_argument("--issues-per-sprint", type=int, default=num_issues_per_sprint)
arg_parser.add_argument("--seed", type=int, default=42,
                        help="Random seed for reproducible sample data")
args = arg_parser.parse_args()

num_projects = args.projects
num_sprints = args.sprints
num_issues_per_sprint = args.issues_per_sprint
random.seed(args.seed)


def get_project_definitions(total_projects):
    selected = []
    for i in range(total_projects):
        if i < len(DEFAULT_PROJECTS):
            selected.append(DEFAULT_PROJECTS[i])
        else:
            key = f"PROJ{str(i + 1).zfill(3)}"
            selected.append((key, f"Project {i + 1} - Variant {i + 1}"))
    return selected


def get_done_transition_id(ticket_key):
    transitions = jira.get_ticket_transitions(ticket_key)

    for transition in transitions:
        status_category = transition.get("to", {}).get("statusCategory", {})
        if status_category.get("key") == "done":
            return transition.get("id")

    for preferred_name in ["Done", "Closed", "Resolved"]:
        for transition in transitions:
            if transition.get("name") == preferred_name:
                return transition.get("id")

    return None


project_definitions = get_project_definitions(num_projects)
project_keys = [d[0] for d in project_definitions]
project_names = [d[1] for d in project_definitions]
project_profiles = [PROJECT_PROFILES[i % len(PROJECT_PROFILES)] for i in range(num_projects)]
epic_seed_names = [
    "Platform Hardening",
    "Observability",
    "Migration",
    "Security",
    "Performance",
    "Customer Requests",
    "Tech Debt",
    "Compliance",
]

total_projects = num_projects
total_sprints = num_projects * num_sprints
total_issues = total_sprints * num_issues_per_sprint
issue_progress_step = max(1, total_issues // 100)

progress_lock = threading.Lock()
progress = {"projects": 0, "sprints": 0, "issues": 0}
stop_event = threading.Event()


def print_progress_line(newline=False):
    project_pct = (progress["projects"] / total_projects * 100) if total_projects else 100.0
    sprint_pct = (progress["sprints"] / total_sprints * 100) if total_sprints else 100.0
    issue_pct = (progress["issues"] / total_issues * 100) if total_issues else 100.0
    line = (
        f"\rProgress | Projects {progress['projects']}/{total_projects} ({project_pct:5.1f}%)"
        f" | Sprints {progress['sprints']}/{total_sprints} ({sprint_pct:5.1f}%)"
        f" | Issues {progress['issues']}/{total_issues} ({issue_pct:5.1f}%)"
    )
    print(line, end="\n" if newline else "", flush=True)


def update_progress(projects=0, sprints=0, issues=0, force=False):
    with progress_lock:
        progress["projects"] += projects
        progress["sprints"] += sprints
        progress["issues"] += issues

        reached_issue_checkpoint = issues and (
            progress["issues"] % issue_progress_step == 0 or progress["issues"] == total_issues
        )
        reached_boundary = projects or sprints
        should_print = force or reached_boundary or reached_issue_checkpoint

        if should_print:
            is_complete = (
                progress["projects"] >= total_projects
                and progress["sprints"] >= total_sprints
                and progress["issues"] >= total_issues
            )
            print_progress_line(newline=force or is_complete)


# Setup
story_point_field_id = None
resolution_date_field_id = None
user = jira.get_user()
preexisting_projects = jira.get_projects(project_keys)
priorities = jira.get_priorities()

if preexisting_projects and args.refresh:
    print("Deleting all projects...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
        executor.map(jira.delete_project, [p["key"] for p in preexisting_projects])
    preexisting_projects = []


def populate(project_key, project_name, profile):
    if stop_event.is_set():
        return

    project = jira.create_project(
        project_key,
        project_name,
        user["accountId"],
        preexisting_projects,
        allow_existing_on_conflict=not args.refresh,
    )

    jira.add_field_to_all_screens(project, story_point_field_id)
    jira.add_field_to_all_screens(project, resolution_date_field_id)

    done_transition_id = None

    epic_count = random.randint(profile["epic_count_range"][0], profile["epic_count_range"][1])
    epic_ids = []
    for i in range(epic_count):
        epic_name = epic_seed_names[i % len(epic_seed_names)]
        epic = jira.create_epic(project_key, f"{epic_name} - {profile['name'].replace('_', ' ').title()}")
        epic_ids.append(epic["key"])

    board_id = project["board"]["id"]
    last_version = None
    sprint_length_weeks = profile["sprint_length_weeks"]

    for i in range(num_sprints, 0, -1):
        if stop_event.is_set():
            break

        end_date = datetime.datetime.now() - datetime.timedelta(weeks=(i * sprint_length_weeks))
        start_date = end_date - datetime.timedelta(weeks=sprint_length_weeks)
        sprint_name = f"{profile['name'].replace('_', ' ').title()} Sprint {num_sprints - i + 1}"
        sprint = jira.create_sprint(board_id, sprint_name, start_date, end_date)

        release_name = f"{profile['version_major']}.{i}.0"
        release_happened = random.random() < profile["release_probability"]
        version = jira.create_version(project["id"], release_name, end_date, release_happened)

        ticket_ids = []
        for _ in range(num_issues_per_sprint):
            if stop_event.is_set():
                break

            issue_types = list(profile["issue_type_weights"].keys())
            issue_weights = list(profile["issue_type_weights"].values())
            issuetype = random.choices(issue_types, weights=issue_weights)[0]
            issue_status = "Closed" if random.random() < profile["close_rate"] else "Opened"

            custom_fields = {}
            if random.random() >= profile["missing_story_points_rate"]:
                custom_fields[story_point_field_id] = random.choice(profile["story_points"])

            if issue_status == "Closed" and random.random() >= profile["missing_resolution_date_rate"]:
                late_days = 0
                if random.random() < profile["late_resolution_rate"]:
                    late_days = random.randint(1, profile["late_resolution_max_days"])
                resolution_date = random.randint(
                    int(start_date.timestamp()),
                    int(end_date.timestamp() + 86400 * late_days),
                )
                resolution_date = datetime.datetime.fromtimestamp(float(resolution_date), tz=datetime.timezone.utc)
                custom_fields[resolution_date_field_id] = resolution_date.isoformat()

            epic_link = None
            if epic_ids and random.random() >= profile["orphan_issue_rate"]:
                epic_link = random.choice(epic_ids)

            affects_version = None
            if issuetype == "Bug" and last_version and random.random() < profile["previous_version_bug_rate"]:
                affects_version = last_version

            fix_version = None
            if issue_status == "Closed" and random.random() < profile["fix_version_rate"]:
                fix_version = version

            ticket = jira.create_ticket(
                project,
                issuetype,
                epic_link,
                affects_version,
                fix_version,
                priorities[random.randint(0, len(priorities) - 1)],
                custom_fields,
            )

            if random.random() >= profile["backlog_rate"]:
                ticket_ids.append(ticket["id"])
            update_progress(issues=1)

            if issue_status == "Closed":
                if done_transition_id is None:
                    done_transition_id = get_done_transition_id(ticket["key"])
                if done_transition_id and random.random() >= profile["skip_done_transition_rate"]:
                    jira.transition_ticket(ticket["key"], done_transition_id)

        if stop_event.is_set():
            break

        if ticket_ids:
            jira.add_issues_to_sprint(sprint["id"], ticket_ids)

        if random.random() >= profile["leave_sprint_open_rate"]:
            jira.close_sprint(sprint["id"])
        update_progress(sprints=1)
        last_version = version

    if not stop_event.is_set():
        update_progress(projects=1)


# Main process

for field in jira.get_fields("Story Points"):
    if field["name"] == "Story Points":
        story_point_field_id = field["id"]
        break
if not story_point_field_id:
    raise RuntimeError("Could not find field definition for 'Story Points'")
jira.add_field_to_default_screen(story_point_field_id)

resolution_date_field_id = jira.create_custom_test_field("Resolution Date", "datetime")["id"]
jira.add_field_to_default_screen(resolution_date_field_id)
context = jira.get_custom_field_context(resolution_date_field_id)
set_issue_types = jira.get_issue_types_for_custom_field_context(resolution_date_field_id, context["id"])
add_issue_types = []
for issue_type in jira.get_issue_types():
    if issue_type["name"] in ["Story", "Bug", "Task"]:
        for existing_id in set_issue_types:
            if issue_type["id"] == existing_id:
                break
        else:
            add_issue_types.append(issue_type["id"])
if add_issue_types:
    jira.add_issue_types_to_context(resolution_date_field_id, context["id"], add_issue_types)

print_progress_line()

interrupted = False
executor = concurrent.futures.ThreadPoolExecutor(max_workers=4)
futures = [
    executor.submit(populate, project_key, project_name, profile)
    for project_key, project_name, profile in zip(project_keys, project_names, project_profiles)
]

try:
    for future in concurrent.futures.as_completed(futures):
        future.result()
except KeyboardInterrupt:
    interrupted = True
    stop_event.set()
    print("\nKeyboard interrupt received. Stopping gracefully...", flush=True)
    for future in futures:
        future.cancel()
    executor.shutdown(wait=False, cancel_futures=True)
finally:
    if not interrupted:
        executor.shutdown(wait=True)

update_progress(force=True)

if interrupted:
    print("Stopped")
    sys.exit(130)

print("Done")
