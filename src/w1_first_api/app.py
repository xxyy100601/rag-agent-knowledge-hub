# 从 fastapi 库里导入两样东西：
#   FastAPI —— 用来创建“应用”对象，后面所有接口都挂在它身上
#   Depends —— 用来做“依赖注入”：让 FastAPI 替我们调用 get_store() 拿数据
from fastapi import Depends, FastAPI
# 从 pydantic 库里导入：
#   BaseModel —— 用来定义“请求体长什么样”的模型
#   Field     —— 给字段加约束（比如长度范围）
from pydantic import BaseModel, Field

# 创建一个 FastAPI 应用；title 只是 /docs 文档页上显示的标题
app = FastAPI(title="W1 first api")


class NoteIn(BaseModel):
    """POST /notes 的请求体模型：title 长度 1~50，content 至少 1 个字符。
    数据不合法时 FastAPI 会自动返回 422，不用自己写 if 判断。"""

    title: str = Field(min_length=1, max_length=50)  # 字符串，长度 1 到 50
    content: str = Field(min_length=1)               # 字符串，至少 1 个字


# 模块级列表：内存里的“笔记仓库”，程序运行期间创建的笔记都存这里（重启就清空）
_notes: list[dict] = []


def get_store() -> list[dict]:
    """返回上面那个笔记仓库。两个 /notes 接口通过 Depends(get_store) 来拿它，
    测试里可以用 app.dependency_overrides 把它替换成别的列表。"""
    return _notes


# ---------- 下面是各个接口 ----------

# GET /health：健康检查，返回 {"status": "ok"}，状态码默认 200
@app.get("/health")
def my_health():
    return {"status": "ok"}


# GET /ping：练习用接口，返回 {"pong": True}
@app.get("/ping")
def ping():
    return {"pong": True}


# GET /notes：返回已创建的全部笔记列表（按创建顺序）。
# 参数 store 由 Depends(get_store) 提供：FastAPI 会先调用 get_store()，把返回值传进来
@app.get("/notes")
def list_notes(store: list[dict] = Depends(get_store)):
    return store


# POST /notes：创建一条笔记，成功时状态码是 201（Created）
@app.post("/notes", status_code=201)
def create_note(note: NoteIn, store: list[dict] = Depends(get_store)):
    # note 是请求体解析并校验后的对象；id 用“当前列表长度 + 1”，第一条就是 1
    record = {"id": len(store) + 1, "title": note.title, "content": note.content}
    store.append(record)  # 把新笔记追加进仓库
    return record         # 返回新创建的笔记（FastAPI 会自动转成 JSON）

@app.get("/user/hello")
def root():
    return {"msg":"我正在学习FastAPI..."}
class Book(BaseModel):
    title: str = Field(min_length=2, max_length=20)      # 书名
    author: str = Field(min_length=2, max_length=10)      # 作者
    publisher: str  ="666出版社" # 出版社
    price: float = Field(gt=0) # 售价（可能有小数，所以用 float 而不是 int）


@app.post("/books")
def add_book(book: Book):
    return book
