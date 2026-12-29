# W1 操作手册：从零写一个 FastAPI 接口

你已经有的：`uv 0.14.0`、Python 3.12.10、FastAPI 0.168、Pydantic v2、pytest 9.2、httpx、ruff（pip / uv 都走清华镜像）。
项目目录：`C:\Users\HP\WorkBuddy\2026-12-17-20-12-41\w1-first-api`

**本周唯一目标**：不查教程，把 `src/w1_first_api/app.py` 写出来，让 `uv run pytest` 的 5 个用例从红变绿，然后和 AI 写的版本逐行对比。

## 本周规则（只这周有效，别破）

1. 写 `app.py` 时**不开自动补全、不让 AI 整段代写**。这是用来找盲区的，不是用来交作业的。
2. 卡住先做三件事（20 分钟）：读报错最后两行 → 看报错指向的那行 → 查 FastAPI 官方文档对应那一页；还不行再问 AI，贴「完整报错 + 你写的几行」，问“为什么不对”，别问“帮我写完”。
3. 不刷视频、不看系统课。文档哪里不懂点哪里。

## 规格（照这个写）

| 接口 | 行为 |
|---|---|
| `GET /health` | 200，响应体 `{"status": "ok"}` |
| `POST /notes` | 请求体 `{"title": str, "content": str}`；`title` 长度 1–50，`content` 至少 1 个字符；合法 → 201，返回 `{"id": int, "title": ..., "content": ...}`，`id` 从 1 开始自增；不合法 → 422（交给框架，不手写） |
| `GET /notes` | 200，返回已创建笔记的列表，按创建顺序 |
| `get_store()` | 返回内存里的笔记容器（`list[dict]`）；两个 `/notes` 接口通过 `Depends(get_store)` 拿到它 |

约定：测试会 `from w1_first_api.app import app, get_store`，所以 `app` 和 `get_store` 必须定义在 `app.py` 顶层，名字一字不差。数据只存进程内存（模块级 list），不接数据库。

## 四步走（总共约 2–3 小时，分两天也行）

### 第 1 步 · 今晚 20 分钟：让 `/health` 变绿

1. 打开 `src/w1_first_api/app.py`，写出 `GET /health`。
2. 在项目目录运行 `uv run pytest -k health`，看到 `1 passed` 就停手。
3. 把服务真跑起来看一眼：
   ```powershell
   cd C:\Users\HP\WorkBuddy\2026-12-17-20-12-41\w1-first-api
   uv run uvicorn w1_first_api.app:app --reload
   ```
   浏览器打开 http://127.0.0.1:8000/health 和 http://127.0.0.1:8000/docs。

> `uv run pytest` 现在是 **1 passed, 4 failed**——`/health` 已经绿了，剩下 4 条是后面三步要补的。只想验证这一条就跑 `uv run pytest -k health`。

### 第 0 步 · 看到空白页写不出来时

`/health` 全部就 6 行。先看、再抄、再擦掉重写——这是 W1 现在该用的学法（“不查教程”指别刷系统课，不是让你在空白页前憋）。

```python
from fastapi import FastAPI

app = FastAPI()              # 新建应用：后面所有路由都挂在它身上

@app.get("/health")          # 装饰器：登记“GET /health 来了就调用下面这个函数”
def health():                # 函数名随便起（改成 my_health 试一下，测试还是绿）
    return {"status": "ok"}  # 返回 dict → FastAPI 自动转 JSON，状态码 200
```

**每样 5 分钟的练法**：

1. 把函数名改成 `my_health`，跑 `uv run pytest -k health`——仍 `1 passed`：路由靠的是装饰器，不靠函数名。
2. 删掉整段 `/health`（装饰器 + 函数），凭记忆重写，再跑；连续两次写对就过。
3. 填空：加一条 `GET /ping` 返回 `{"pong": True}`，并在 `tests/test_mine.py` 里写它的测试（照 `test_health` 抄结构）：

```python
@app.get("/ping")
def ping():
    return {"pong": ???}    # 把 ??? 换成 True
```

```python
from fastapi.testclient import TestClient
from w1_first_api.app import app

client = TestClient(app)

def test_ping():
    r = client.get("/ping")
    assert r.status_code == ???
    assert r.json() == ???
```

### 第 2 步 · `POST /notes`：Pydantic 校验 + 201

只给方向：定义一个 `BaseModel` 子类当请求体，用 `Field` 约束长度，装饰器里设 `status_code=201`，把数据追加进 store，返回带 `id` 的 dict。跑 `uv run pytest -k create`。

### 第 3 步 · `GET /notes` + 依赖注入

只给方向：模块级 `_notes: list[dict] = []`；`def get_store() -> list[dict]: return _notes`；两个 `/notes` 接口用 `Depends(get_store)` 取 store；`id` 用 `len(notes) + 1` 这种和容器长度挂钩的算法（测试最后一条会把 store 整个换掉，写死自增计数器会挂）。跑 `uv run pytest`，目标 `5 passed`。

### 第 4 步 · 让 AI 写同一份规格，逐行对比

新建 `w1-compare.md`，把下面这段话发给 AI（任意一个助手）：

> 用 FastAPI + Pydantic v2 实现：GET /health 返回 {"status":"ok"}；POST /notes 接收 {title, content}，title 1–50 字、content 至少 1 字，合法返回 201 和 {id, title, content}，id 从 1 自增；GET /notes 返回列表；数据存内存，通过依赖注入 get_store() 提供。只给代码。

拿到它的版本后，和你自己的 `app.py` 逐行对照，在 `w1-compare.md` 里写 **至少 3 条**：

- 它多做了什么、你漏了什么（例如 `async def`？`Field` 还是手写 if？`Annotated` 还是默认参数？）
- 你多做了什么、它没做
- 每条 1–2 句“为什么这么写 / 不改会怎样”

## 周日验收（不通过就别进 W2）

- [ ] `uv run pytest -q` → 6 passed（验收 5 条 + 你的 ping 1 条）
- [ ] **改坏 4 处**：见下面「验收：改坏它」——不用默写，改一行、先猜、再跑
- [ ] 3 分钟答出下面 6 题（对着空气讲，讲不清 = 没学会）：

1. `@app.get("/health")` 这个装饰器实际做了什么？
2. `Field(min_length=1, max_length=50)` 是在哪一步校验的？不写 `Field` 会怎样？
3. 422 是谁返回的——FastAPI 还是 Pydantic？
4. `Depends(get_store)` 换来了什么？第 5 条测试为什么能靠它把内存换掉？
5. `uv run pytest` 和直接敲 `pytest` 差在哪？虚拟环境从哪来？
6. uvicorn 命令里的 `w1_first_api.app:app` 分别指什么？

## 验收：改坏它（替代「关掉 AI 重写」）

AI 可以继续写代码。你要证明的只有一件：**它写的东西被改错一格，你能提前知道会坏在哪。** 不用默写——改一行、先猜、再跑、再恢复。

改之前先备份：`Copy-Item src\w1_first_api\app.py src\w1_first_api\app.py.bak`；每做完一题就 `Copy-Item src\w1_first_api\app.py.bak src\w1_first_api\app.py -Force` 恢复。

| # | 改哪一行 | 先猜 | 跑 |
|---|---|---|---|
| 1 | 删掉 `@app.post("/notes", status_code=201)` 里的 `status_code=201` | 哪条红？断言里两个数字各是什么？ | `uv run pytest -q` |
| 2 | 删掉 `create_note` 的 `store: list[dict] = Depends(get_store)` 参数，函数体里的 `store` 全改回 `_notes` | 哪条红？为什么 | `uv run pytest -q` |
| 3 | 删掉 `@app.get("/notes")` 这行装饰器，函数留着 | `test_list_notes_contains_created` 会是 404 还是 405 | `uv run pytest -q` |
| 4 | 把 `content: str = Field(min_length=1)` 改成 `content: str` | 发 `{"title":"a","content":""}` 变 201 还是 422？现在 6 条测试里有谁会红？ | `uv run pytest -q` |

第 4 题没有测试会红——这正说明“测试没覆盖的地方，改坏了你也看不见”。在 `tests/test_mine.py` 补一条再看：

```python
def test_empty_content_422():
    r = client.post("/notes", json={"title": "a", "content": ""})
    assert r.status_code == 422
```

再跑会变红——这就是 W10 评测的雏形：**先定义“对”，再让机器替你盯着。**

四题全猜对（或猜错后知道为什么）＝ W1 过。最后恢复 `app.py`，`uv run pytest -q` 回到 6 passed。

## 这个项目里各文件是什么

```
w1-first-api/
├─ pyproject.toml        # 依赖与版本（fastapi / uvicorn / pytest / httpx / ruff）
├─ uv.lock               # 锁定的精确版本，别手改
├─ src/w1_first_api/
│  ├─ __init__.py
│  └─ app.py             # ← 你唯一要改的文件
└─ tests/
   └─ test_acceptance.py # 验收测试，别改
```

做完第 4 步，把 `w1-compare.md` 贴在对话里，我帮你判断你漏的是哪一类（校验、状态码、依赖注入，还是别的），再决定 W2 怎么练。
