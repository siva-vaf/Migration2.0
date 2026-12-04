"""Flask REST API for items."""
from flask import Flask, jsonify, request

from store import ItemStore


def create_app(store: ItemStore | None = None) -> Flask:
    app = Flask(__name__)
    items = store or ItemStore()

    @app.get("/health")
    def health():
        return jsonify(status="ok")

    @app.get("/items")
    def list_items():
        return jsonify(items.list())

    @app.post("/items")
    def create_item():
        data = request.get_json(silent=True) or {}
        try:
            item = items.create(data.get("name"), data.get("price", 0))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        return jsonify(item), 201

    @app.get("/items/<int:item_id>")
    def get_item(item_id: int):
        item = items.get(item_id)
        if item is None:
            return jsonify(error="not found"), 404
        return jsonify(item)

    @app.put("/items/<int:item_id>")
    def update_item(item_id: int):
        data = request.get_json(silent=True) or {}
        try:
            item = items.update(item_id, data)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        if item is None:
            return jsonify(error="not found"), 404
        return jsonify(item)

    @app.delete("/items/<int:item_id>")
    def delete_item(item_id: int):
        if not items.delete(item_id):
            return jsonify(error="not found"), 404
        return "", 204

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=False)
