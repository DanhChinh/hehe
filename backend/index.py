import os
from flask import Flask, render_template
from flask_cors import CORS
from flask_socketio import SocketIO, emit

from handle_db import handle_progress
from trading_manager import get_tmm_instance

app = Flask(__name__, template_folder="../", static_folder="../frontend")
CORS(app)

socketio = SocketIO(app, cors_allowed_origins="*", async_mode="threading")

@app.route("/")
def home():
    return render_template("index.html")


@app.route("/stk")
def stk():
    return render_template("stk.html")


@socketio.on("predict")
def handle_predict(msg):
    sid = msg.get("sid")
    progress = msg.get("progress")
    print(f"_______________{sid}__________________")

    # Lấy instance trước để đồng bộ đúng bộ đặc trưng (2D cũ hoặc 30 bước đầy đủ)
    tmm = get_tmm_instance()
    x_pred = handle_progress(
        progress,
        isEnd=False,
        rich=tmm.uses_rich_features,
        feature_columns=tmm.feature_columns,
        max_steps=30,
    )
    print("x_pred len:", len(x_pred) if x_pred is not None else None)

    tmm.make_predict(x_pred, sid=sid)

    emit("info", {"sid": sid, "data": tmm.get_all_info()})


@socketio.on("check")
def handle_check(msg):
    result = msg.get("rs")

    tmm = get_tmm_instance()
    tmm.check(result)

    emit("info", {"data": tmm.get_all_info()})

@socketio.on("toggle_play")
def handle_toggle_play(msg):
    isPlay = msg.get("isPlay")
    if not isinstance(isPlay, bool):
        emit("error", {"message": "isPlay must be boolean"})
        return
    tmm = get_tmm_instance()
    for item in tmm.arr:
        item.autoPlay = False
        item.isPlay = isPlay
        item._tp_sl_locked = False
    emit("info", {"data": tmm.get_all_info()})

@socketio.on("set_property")
def handle_set_property(msg):
    idx = msg.get("idx")
    prop = msg.get("prop")
    val = msg.get("val")
    tmm = get_tmm_instance()
    updated = tmm.set_property(idx, prop, val)
    if not updated:
        emit("error", {"message": "Invalid property, index, or value"})
        return
    emit("info", {"data": tmm.get_all_info()})


@socketio.on("connect")
def handle_connect(auth=None):
    print("✅ Client connected")
    tmm = get_tmm_instance()
    emit("info", {"data": tmm.get_all_info()})


@socketio.on("disconnect")
def handle_disconnect():
    print("❌ Client disconnected")



if __name__ == "__main__":
    socketio.run(app, host="0.0.0.0", port=5000, debug=False)
