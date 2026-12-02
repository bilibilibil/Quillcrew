PROJECTS = [{"name": "Cedar", "status": "active"}, {"name": "Ember", "status": "paused"}]


def projects(status=""):
    if status == "":
        return 200, PROJECTS
    if status in ("active", "paused"):
        return 200, [project for project in PROJECTS if project["status"] == status]
    return 400, {"error": "Invalid status"}
