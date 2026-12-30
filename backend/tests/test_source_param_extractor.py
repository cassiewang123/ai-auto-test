"""源码传参契约提取器单元测试（Java/Spring Boot 与 Python/FastAPI）。"""

from __future__ import annotations

from pathlib import Path

from app.services.source_param_extractor import (
    build_source_contract_index,
    match_endpoint_contract,
)


def _write(root: Path, rel: str, content: str) -> None:
    target = root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def test_java_controller_extracts_dto_inheritance_nesting_and_annotations(tmp_path):
    _write(
        tmp_path,
        "dto/BaseReq.java",
        """
        package demo.dto;
        import javax.validation.constraints.*;
        public class BaseReq {
            @NotBlank
            private String tenantId;
            private Integer pageNum = 1;
        }
        """,
    )
    _write(
        tmp_path,
        "dto/ItemDto.java",
        """
        package demo.dto;
        import javax.validation.constraints.*;
        public class ItemDto {
            @NotNull
            private String skuCode;
            @Min(1)
            private Integer qty;
        }
        """,
    )
    _write(
        tmp_path,
        "dto/OrderCreateReq.java",
        """
        package demo.dto;
        import com.fasterxml.jackson.annotation.JsonProperty;
        import javax.validation.constraints.*;
        import java.util.List;
        public class OrderCreateReq extends BaseReq {
            @NotBlank
            @Size(min = 2, max = 12)
            @JsonProperty("dcl_etps_no")
            private String dclEtpsNo;
            private List<ItemDto> items;
            private static final long serialVersionUID = 1L;
        }
        """,
    )
    _write(
        tmp_path,
        "controller/OrderController.java",
        """
        package demo.controller;
        import demo.dto.*;
        import org.springframework.web.bind.annotation.*;
        import javax.servlet.http.HttpServletRequest;
        import java.util.List;
        import java.util.Map;

        @RestController
        @RequestMapping("/api/orders")
        public class OrderController {
            @PostMapping("/create")
            public Object create(HttpServletRequest req, @RequestBody OrderCreateReq body) {
                return null;
            }

            @GetMapping("/detail/{id}")
            public Object detail(
                @PathVariable("id") String orderId,
                @RequestParam(name = "withItems", required = false, defaultValue = "false") Boolean withItems
            ) {
                return null;
            }

            @PostMapping("/batch")
            public Object batch(@RequestBody List<ItemDto> items) {
                return null;
            }

            @PostMapping("/dynamic")
            public Object dynamic(@RequestBody Map<String, Object> payload) {
                Object code = payload.get("etpsNo");
                return code;
            }

            @GetMapping("/search")
            public Object search(@ModelAttribute BaseReq query) {
                return null;
            }
        }
        """,
    )

    index = build_source_contract_index(str(tmp_path))
    assert index.dto_count >= 3

    create_c = match_endpoint_contract("/api/orders/create", "POST", index.contracts)
    assert create_c is not None
    assert create_c.http_method == "POST"
    assert create_c.body_required is True
    assert create_c.body_is_open is False
    field_map = {f.name: f for f in create_c.body_fields}
    assert "tenantId" in field_map and field_map["tenantId"].required is True
    assert field_map["pageNum"].default_value == 1
    assert "dcl_etps_no" in field_map
    assert field_map["dcl_etps_no"].required is True
    assert field_map["dcl_etps_no"].max_length == 12
    assert field_map["dcl_etps_no"].min_length == 2
    assert field_map["items"].type_name == "array"
    assert any(nf.name == "skuCode" for nf in field_map["items"].nested_fields)
    assert "serialVersionUID" not in field_map

    # HTTP 方法不匹配时仍能命中正确路由以便报出 method_mismatch
    wrong_method_c = match_endpoint_contract("/api/orders/create", "GET", index.contracts)
    assert wrong_method_c is not None
    assert wrong_method_c.http_method == "POST"

    detail_c = match_endpoint_contract("{{baseUrl}}/api/orders/detail/9988", "GET", index.contracts)
    assert detail_c is not None
    assert [p.name for p in detail_c.path_params] == ["id"]
    assert len(detail_c.query_params) == 1
    assert detail_c.query_params[0].name == "withItems"
    assert detail_c.query_params[0].default_value is False

    batch_c = match_endpoint_contract("/api/orders/batch", "POST", index.contracts)
    assert batch_c is not None
    assert batch_c.body_is_array is True
    assert any(f.name == "skuCode" for f in batch_c.body_fields)

    dyn_c = match_endpoint_contract("/api/orders/dynamic", "POST", index.contracts)
    assert dyn_c is not None
    assert dyn_c.body_is_open is True
    assert any(f.name == "etpsNo" for f in dyn_c.body_fields)

    search_c = match_endpoint_contract("/api/orders/search", "GET", index.contracts)
    assert search_c is not None
    assert search_c.body_type_name is None
    assert any(f.name == "tenantId" for f in search_c.query_params)


def test_fastapi_router_extracts_pydantic_and_query_params(tmp_path):
    _write(
        tmp_path,
        "routers/items.py",
        '''
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from typing import Optional

router = APIRouter(prefix="/v1/items")

class BasePayload(BaseModel):
    org_id: str = Field(..., max_length=20)

class ItemCreate(BasePayload):
    title: str = Field(..., min_length=1, max_length=50)
    price: float = Field(..., ge=0)
    note: Optional[str] = None
    count: int = 1

@router.post("/create")
def create_item(payload: ItemCreate, dry_run: bool = Query(False), db=Depends(lambda: None)):
    return {}

@router.get("/{item_id}")
async def get_item(item_id: int, verbose: bool = False):
    return {}
        ''',
    )

    index = build_source_contract_index(str(tmp_path))
    create_c = match_endpoint_contract("/v1/items/create", "POST", index.contracts)
    assert create_c is not None
    assert create_c.body_required is True
    fields = {f.name: f for f in create_c.body_fields}
    assert fields["org_id"].required is True and fields["org_id"].max_length == 20
    assert fields["title"].required is True and fields["title"].max_length == 50
    assert fields["price"].type_name == "number"
    assert fields["note"].required is False
    assert fields["count"].required is False and fields["count"].default_value == 1
    assert [q.name for q in create_c.query_params] == ["dry_run"]

    get_c = match_endpoint_contract("/v1/items/123", "GET", index.contracts)
    assert get_c is not None
    assert [p.name for p in get_c.path_params] == ["item_id"]
    assert [q.name for q in get_c.query_params] == ["verbose"]
