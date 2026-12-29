# 请求体 - 字段 - FastAPI
URL: https://fastapi.tiangolo.com/zh/tutorial/body-fields/

请求体 - 字段 - FastAPI

# 请求体 - 字段¶

AI 编程智能体

使用与你安装的版本对应的官方 FastAPI 技能。在你的项目目录中安装：

```
uvx library-skills

```

参阅 使用 AI 开发。

🌐 由 AI 与人类协作翻译

本翻译由人类引导的 AI 生成。🤝

可能存在误解原意或不够自然等问题。🤖

你可以通过帮助我们更好地引导 AI LLM来改进此翻译。

英文版本

与在路径操作函数中使用 `Query`、`Path` 、`Body` 声明校验与元数据的方式一样，可以使用 Pydantic 的 `Field` 在 Pydantic 模型内部声明校验和元数据。

## 导入 `Field`¶

首先，从 Pydantic 中导入 `Field`：

```
from typing import Annotated

from fastapi import Body, FastAPI
from pydantic import BaseModel, Field

app = FastAPI()

class Item(BaseModel):
    name: str
    description: str | None = Field(
        default=None, title="The description of the item", max_length=300
    )
    price: float = Field(gt=0, description="The price must be greater than zero")
    tax: float | None = None

@app.put("/items/{item_id}")
async def update_item(item_id: int, item: Annotated[Item, Body(embed=True)]):
    results = {"item_id": item_id, "item": item}
    return results

```

🤓 Other versions and variants

non-Annotated

Tip

Prefer to use the `Annotated` version if possible.

```
from fastapi import Body, FastAPI
from pydantic import BaseModel, Field

app = FastAPI()

class Item(BaseModel):
    name: str
    description: str | None = Field(
        default=None, title="The description of the item", max_length=300
    )
    price: float = Field(gt=0, description="The price must be greater than zero")
    tax: float | None = None

@app.put("/items/{item_id}")
async def update_item(item_id: int, item: Item = Body(embed=True)):
    results = {"item_id": item_id, "item": item}
    return results

```

警告

注意，与从 `fastapi` 导入 `Query`，`Path`、`Body` 不同，要直接从 `pydantic` 导入 `Field` 。

## 声明模型属性¶

然后，使用 `Field` 定义模型的属性：

```
from typing import Annotated

from fastapi import Body, FastAPI
from pydantic import BaseModel, Field

app = FastAPI()

class Item(BaseModel):
    name: str
    description: str | None = Field(
        default=None, title="The description of the item", max_length=300
    )
    price: float = Field(gt=0, description="The price must be greater than zero")
    tax: float | None = None

@app.put("/items/{item_id}")
async def update_item(item_id: int, item: Annotated[Item, Body(embed=True)]):
    results = {"item_id": item_id, "item": item}
    return results

```

🤓 Other versions and variants

non-Annotated

Tip

Prefer to use the `Annotated` version if possible.

```
from fastapi import Body, FastAPI
from pydantic import BaseModel, Field

app = FastAPI()

class Item(BaseModel):
    name: str
    description: str | None = Field(
        default=None, title="The description of the item", max_length=300
    )
    price: float = Field(gt=0, description="The price must be greater than zero")
    tax: float | None = None

@app.put("/items/{item_id}")
async def update_item(item_id: int, item: Item = Body(embed=True)):
    results = {"item_id": item_id, "item": item}
    return results

```

`Field` 的工作方式和 `Query`、`Path`、`Body` 相同，参数也相同。

技术细节

实际上，`Query`、`Path` 以及你接下来会看到的其它对象，会创建公共 `Param` 类的子类的对象，而 `Param` 本身是 Pydantic 中 `FieldInfo` 的子类。

Pydantic 的 `Field` 返回也是 `FieldInfo` 的类实例。

`Body` 直接返回的也是 `FieldInfo` 的子类的对象。后文还会介绍一些 `Body` 的子类。

注意，从 `fastapi` 导入的 `Query`、`Path` 等对象实际上都是返回特殊类的函数。

提示

注意，模型属性的类型、默认值及 `Field` 的代码结构与路径操作函数的参数相同，只不过是用 `Field` 替换了`Path`、`Query`、`Body`。

## 添加更多信息¶

可以在 `Field`、`Query`、`Body` 等对象里使用 `json_schema_extra` 声明更多信息，并且生成的 JSON Schema 中也会集成这些信息。

声明示例一章中将详细介绍添加更多信息的知识。

警告

在 `json_schema_extra` 中传递的额外键也会出现在你的应用生成的 OpenAPI 架构中。 由于这些键不一定属于 OpenAPI 规范的一部分，某些 OpenAPI 工具（例如 OpenAPI 验证器）可能无法处理你生成的架构。

## 小结¶

Pydantic 的 `Field` 可以为模型属性声明更多校验和元数据。

还可以使用 `json_schema_extra` 传递额外的 JSON Schema 元数据。
