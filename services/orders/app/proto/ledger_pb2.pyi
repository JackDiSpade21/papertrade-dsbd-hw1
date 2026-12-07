from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class TradeSide(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    TRADE_SIDE_UNSPECIFIED: _ClassVar[TradeSide]
    TRADE_SIDE_BUY: _ClassVar[TradeSide]
    TRADE_SIDE_SELL: _ClassVar[TradeSide]

class ExecutionStatus(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    EXECUTION_STATUS_UNSPECIFIED: _ClassVar[ExecutionStatus]
    EXECUTION_STATUS_FILLED: _ClassVar[ExecutionStatus]
    EXECUTION_STATUS_REJECTED: _ClassVar[ExecutionStatus]
TRADE_SIDE_UNSPECIFIED: TradeSide
TRADE_SIDE_BUY: TradeSide
TRADE_SIDE_SELL: TradeSide
EXECUTION_STATUS_UNSPECIFIED: ExecutionStatus
EXECUTION_STATUS_FILLED: ExecutionStatus
EXECUTION_STATUS_REJECTED: ExecutionStatus

class ExecuteTradeRequest(_message.Message):
    __slots__ = ("order_id", "user_id", "symbol", "side", "quantity", "unit_price", "price_date")
    ORDER_ID_FIELD_NUMBER: _ClassVar[int]
    USER_ID_FIELD_NUMBER: _ClassVar[int]
    SYMBOL_FIELD_NUMBER: _ClassVar[int]
    SIDE_FIELD_NUMBER: _ClassVar[int]
    QUANTITY_FIELD_NUMBER: _ClassVar[int]
    UNIT_PRICE_FIELD_NUMBER: _ClassVar[int]
    PRICE_DATE_FIELD_NUMBER: _ClassVar[int]
    order_id: str
    user_id: str
    symbol: str
    side: TradeSide
    quantity: int
    unit_price: str
    price_date: str
    def __init__(self, order_id: _Optional[str] = ..., user_id: _Optional[str] = ..., symbol: _Optional[str] = ..., side: _Optional[_Union[TradeSide, str]] = ..., quantity: _Optional[int] = ..., unit_price: _Optional[str] = ..., price_date: _Optional[str] = ...) -> None: ...

class ExecuteTradeResponse(_message.Message):
    __slots__ = ("status", "rejection_code", "was_duplicate", "resulting_cash", "resulting_shares")
    STATUS_FIELD_NUMBER: _ClassVar[int]
    REJECTION_CODE_FIELD_NUMBER: _ClassVar[int]
    WAS_DUPLICATE_FIELD_NUMBER: _ClassVar[int]
    RESULTING_CASH_FIELD_NUMBER: _ClassVar[int]
    RESULTING_SHARES_FIELD_NUMBER: _ClassVar[int]
    status: ExecutionStatus
    rejection_code: str
    was_duplicate: bool
    resulting_cash: str
    resulting_shares: int
    def __init__(self, status: _Optional[_Union[ExecutionStatus, str]] = ..., rejection_code: _Optional[str] = ..., was_duplicate: bool = ..., resulting_cash: _Optional[str] = ..., resulting_shares: _Optional[int] = ...) -> None: ...
