"""Architecture map: layers and imports come from the files themselves."""

from app.tools import architecture_map
from app.tools.architecture_map import build_graph, classify


def _edges(graph) -> set[tuple[str, str]]:
    return {(e["source"].split("/", 1)[1], e["target"].split("/", 1)[1]) for e in graph.as_dict()["edges"]}


def test_python_flask_project() -> None:
    files = {
        "proj/run.py": "from app import create_app\napp = create_app()\n",
        "proj/app/__init__.py": "from flask import Flask\nfrom .routes import bp\nfrom . import db\napp = Flask(__name__)\n",
        "proj/app/routes.py": "from .repository import list_tasks\nfrom app.errors import ApiError\nbp = Blueprint('x', __name__)\n",
        "proj/app/repository.py": "from .db import get_db\n",
        "proj/app/db.py": "import sqlite3\n",
        "proj/app/errors.py": "class ApiError(Exception): ...\n",
        "proj/tests/test_x.py": "from app.routes import bp\n",
        "proj/README.md": "not code",
    }
    graph = build_graph(files)
    layers = {n.label: n.layer for n in graph.nodes}
    assert layers == {"run.py": "entry", "app/__init__.py": "entry", "app/routes.py": "api", "app/repository.py": "data",
                      "app/db.py": "data", "app/errors.py": "support", "tests/test_x.py": "tests"}
    assert _edges(graph) == {("run.py", "app/__init__.py"), ("app/__init__.py", "app/routes.py"),
                             ("app/__init__.py", "app/db.py"), ("app/routes.py", "app/repository.py"),
                             ("app/routes.py", "app/errors.py"), ("app/repository.py", "app/db.py"),
                             ("tests/test_x.py", "app/routes.py")}


def test_typescript_and_java_imports() -> None:
    ts = {
        "web/src/index.ts": "import { router } from './routes';\nconst a = require('./config.js');\n",
        "web/src/routes/index.ts": "import svc from '../services/tasks.js'\nrouter.get('/x')\n",
        "web/src/services/tasks.ts": "import express from 'express'\n",
        "web/src/config.js": "",
    }
    assert _edges(build_graph(ts)) == {("src/index.ts", "src/routes/index.ts"), ("src/index.ts", "src/config.js"),
                                       ("src/routes/index.ts", "src/services/tasks.ts")}
    java = {
        "svc/src/main/java/com/x/web/TaskController.java":
            "package com.x.web;\nimport com.x.service.TaskService;\n@RestController class TaskController {}",
        "svc/src/main/java/com/x/service/TaskService.java": "package com.x.service;\nclass TaskService { TaskRepo r; }",
        "svc/src/main/java/com/x/service/TaskRepo.java": "package com.x.service;\ninterface TaskRepo {}",
    }
    edges = _edges(build_graph(java))
    assert ("src/main/java/com/x/web/TaskController.java", "src/main/java/com/x/service/TaskService.java") in edges
    assert ("src/main/java/com/x/service/TaskService.java", "src/main/java/com/x/service/TaskRepo.java") in edges


def test_classify_by_content_and_folder() -> None:
    assert classify("src/thing.py", "app = FastAPI()") == "entry"
    assert classify("src/thing.py", "@router.get('/')\ndef x(): ...") == "api"
    assert classify("app/models/user.py", "class User: ...") == "data"
    assert classify("src/UserServiceTest.java", "") == "tests"
    assert classify("lib/helpers.py", "") == "other"


def test_large_projects_are_grouped_by_folder(monkeypatch) -> None:
    monkeypatch.setattr(architecture_map, "MAX_FILE_NODES", 3)
    files = {f"p/app/routes/r{i}.py": "from app.db import x" for i in range(4)} | {"p/app/db/__init__.py": "", "p/x.py": ""}
    graph = build_graph(files)
    assert graph.grouped
    routes = next(n for n in graph.nodes if n.label == "app/routes/")
    assert routes.files == 4 and routes.layer == "api"
    assert (routes.id, next(n.id for n in graph.nodes if n.label == "app/db/")) in graph.edges
