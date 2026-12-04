"""sr_f08 · 乙分栏：并丝页不得把「未判级」刷成「可入」假绿。

本文件只守**页面/读模型呈现口径**：未判级黑板在 /api/ply/board 的判定必须是
阻断（tone=block、can_formal_ply=false、徽标含“未判级”），并丝页两栏
（影子并丝匣 / 正式并丝栏）与黑板页、纤度封存页、总览页、登录页五页齐备、
导航互通，前端徽标颜色由服务端 tone 驱动而非硬编码假绿。

正式栏到底增不增、事务边界如何，归 sr_f08_board_ply.py（甲口径分栏）；
并发锁双成归 sr_f08_race_board.py。三者口径不混用。

红灯要求：实现前 /ply.html、/api/ply/board 尚不存在，本文件必须先红。
"""
from __future__ import annotations

from sr_f08_support import (
    INCIDENT_BOARD_CODE,
    LOCK_NAME,
    plant_incident,
)

FIVE_PAGES = ["login.html", "index.html", "board.html", "ply.html", "denier.html"]


def _db():
    import app as app_mod

    return app_mod.db()


def test_five_required_pages_all_serve(client):
    """五页：黑板页、并丝页、纤度封存页、总览页、登录页全部 200。"""
    for page in FIVE_PAGES:
        r = client.get(f"/{page}")
        assert r.status_code == 200, f"{page} -> {r.status_code}: {r.text[:200]}"


def test_ply_page_is_split_into_shadow_and_formal_columns_with_lock_note(client):
    """并丝页必须分栏：影子并丝匣 vs 正式并丝栏，并明示锁名与阻断口径。"""
    html = client.get("/ply.html")
    assert html.status_code == 200
    text = html.text
    assert 'data-page="ply"' in text
    assert "影子并丝匣" in text
    assert "正式并丝栏" in text
    assert LOCK_NAME in text
    # 阻断色样式钩子必须存在（红/胭脂阻断，而不是绿色可入）
    assert "tone-block" in text or "tone-block" in client.get("/assets/app.css").text
    # 导航互通：黑板页 ↔ 并丝页都在导航里
    assert 'href="/board.html"' in text
    assert 'href="/ply.html"' in text

    board_html = client.get("/board.html").text
    assert 'data-page="board"' in board_html
    assert "黑板条干" in board_html
    assert 'href="/ply.html"' in board_html
    assert 'href="/denier.html"' in board_html


def test_navigation_carries_new_chain_across_existing_pages(client):
    """既有页面导航也要接入黑板/并丝两页，禁止只在孤立新页里改角标。"""
    for page in ["index.html", "denier.html", "cocoon.html", "cook.html", "skein.html", "stubs.html"]:
        html = client.get(f"/{page}").text
        assert 'href="/board.html"' in html, page
        assert 'href="/ply.html"' in html, page


def test_frontend_badge_tone_is_server_driven_no_fake_green(client):
    """app.js 并丝页渲染必须消费服务端 tone 并映射到阻断样式，不得硬编码可入绿。"""
    js = client.get("/assets/app.js").text
    css = client.get("/assets/app.css").text
    assert "plyPage" in js
    assert "/api/ply/board" in js
    assert "tone-block" in css
    # JS 中存在 tone -> 徽标 class 的映射，且 block 落到 tone-block
    assert "tone" in js
    assert "tone-block" in js
    # 并丝页源码不得把未判级/阻断行渲染成 ok 绿徽标
    assert 'tone === "block"' in js or "tone==='block'" in js or 'tone === \'block\'' in js


def test_ungraded_board_projection_is_block_not_fake_green(client, auth):
    """核心假绿断言：辛班未判级黑板的读模型判定是 block，不是“可入”。"""
    plant_incident(_db())
    r = client.get("/api/ply/board", headers=auth)
    assert r.status_code == 200, r.text
    data = r.json()

    assert data["lock_name"] == LOCK_NAME
    board = next(b for b in data["board_view"] if b["board_code"] == INCIDENT_BOARD_CODE)
    assert int(board["graded"]) == 0
    assert board["grade"] == ""
    assert board["can_formal_ply"] is False
    assert board["eligible"] is False
    assert board["tone"] == "block"
    assert "未判级" in board["badge"]
    assert "可入" not in board["badge"]

    # 页面拿到的计数必须包含这条拦截，而不是报“全部可入”。
    assert data["counts"]["ungraded"] >= 1
    assert data["all_clear"] is False

    # 夹具里那条事故正式行必须带违规标记，页面据此显示事故红标。
    illegal = next(p for p in data["formal"] if p["plan_code"] == "PL-辛-08")
    assert illegal["gate_ok"] is False
    assert illegal["violation"] is True


def test_ply_board_endpoint_requires_login(client):
    """读口径同样要登录；未登录不得取并丝判定。"""
    r = client.get("/api/ply/board")
    assert r.status_code in (401, 403)
