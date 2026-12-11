"""Adaptive Cards v1.5 models, modeled from `_schema_adaptive-card-1.6.json` (microsoft/AdaptiveCards, MIT).

The schema's enums are case-insensitive, but serpyco-rs Enum matching is exact, so the title-case spellings
that occur in the samples are extra members (`*_TC`). No `from __future__ import annotations`: serpyco-rs
reads the discriminator Literal from the raw `Field.type`; recursive references are quoted.
"""

from dataclasses import dataclass, field
from datetime import date, time
from enum import Enum
from typing import Annotated, Any, Literal

from serpyco_rs.metadata import Alias, Discriminator


SERIALIZER_KWARGS = {'camelcase_fields': True, 'omit_none': True}


class Spacing(Enum):
    DEFAULT = 'default'
    NONE = 'none'
    SMALL = 'small'
    MEDIUM = 'medium'
    LARGE = 'large'
    EXTRA_LARGE = 'extraLarge'
    PADDING = 'padding'
    NONE_TC = 'None'
    SMALL_TC = 'Small'


class HorizontalAlignment(Enum):
    LEFT = 'left'
    CENTER = 'center'
    RIGHT = 'right'
    CENTER_TC = 'Center'
    RIGHT_TC = 'Right'


class VerticalAlignment(Enum):
    TOP = 'top'
    CENTER = 'center'
    BOTTOM = 'bottom'
    CENTER_TC = 'Center'


class BlockElementHeight(Enum):
    AUTO = 'auto'
    STRETCH = 'stretch'


class Colors(Enum):
    DEFAULT = 'default'
    DARK = 'dark'
    LIGHT = 'light'
    ACCENT = 'accent'
    GOOD = 'good'
    WARNING = 'warning'
    ATTENTION = 'attention'
    ACCENT_TC = 'Accent'
    ATTENTION_TC = 'Attention'


class FontSize(Enum):
    DEFAULT = 'default'
    SMALL = 'small'
    MEDIUM = 'medium'
    LARGE = 'large'
    EXTRA_LARGE = 'extraLarge'
    LARGE_TC = 'Large'
    EXTRA_LARGE_TC = 'ExtraLarge'


class FontWeight(Enum):
    DEFAULT = 'default'
    LIGHTER = 'lighter'
    BOLDER = 'bolder'
    BOLDER_TC = 'Bolder'


class FontType(Enum):
    DEFAULT = 'default'
    MONOSPACE = 'monospace'


class TextBlockStyle(Enum):
    DEFAULT = 'default'
    HEADING = 'heading'


class ContainerStyle(Enum):
    DEFAULT = 'default'
    EMPHASIS = 'emphasis'
    GOOD = 'good'
    ATTENTION = 'attention'
    WARNING = 'warning'
    ACCENT = 'accent'


class ImageSize(Enum):
    AUTO = 'auto'
    STRETCH = 'stretch'
    SMALL = 'small'
    MEDIUM = 'medium'
    LARGE = 'large'
    SMALL_TC = 'Small'
    STRETCH_TC = 'Stretch'


class ImageStyle(Enum):
    DEFAULT = 'default'
    PERSON = 'person'


class ImageFillMode(Enum):
    COVER = 'cover'
    REPEAT_HORIZONTALLY = 'repeatHorizontally'
    REPEAT_VERTICALLY = 'repeatVertically'
    REPEAT = 'repeat'


class ActionStyle(Enum):
    DEFAULT = 'default'
    POSITIVE = 'positive'
    DESTRUCTIVE = 'destructive'


class ActionMode(Enum):
    PRIMARY = 'primary'
    SECONDARY = 'secondary'


class TextInputStyle(Enum):
    TEXT = 'text'
    TEL = 'tel'
    URL = 'url'
    EMAIL = 'email'
    PASSWORD = 'password'


class ChoiceInputStyle(Enum):
    COMPACT = 'compact'
    EXPANDED = 'expanded'
    FILTERED = 'filtered'


class InputLabelPosition(Enum):
    INLINE = 'inline'
    ABOVE = 'above'


@dataclass(kw_only=True)
class ActionBase:
    id: str | None = None
    title: str | None = None
    icon_url: str | None = None
    style: ActionStyle | None = None
    mode: ActionMode | None = None
    tooltip: str | None = None
    is_enabled: bool | None = None
    role: str | None = None


@dataclass(kw_only=True)
class ActionOpenUrl(ActionBase):
    type: Literal['Action.OpenUrl']
    url: str


@dataclass(kw_only=True)
class ActionSubmit(ActionBase):
    type: Literal['Action.Submit']
    data: dict[str, Any] | str | None = None  # free-form payload echoed back to the bot
    associated_inputs: str | None = None


@dataclass(kw_only=True)
class ActionExecute(ActionBase):
    type: Literal['Action.Execute']
    verb: str | None = None
    data: dict[str, Any] | str | None = None
    associated_inputs: str | None = None


@dataclass(kw_only=True)
class ActionShowCard(ActionBase):
    type: Literal['Action.ShowCard']
    card: 'AdaptiveCard | None' = None


@dataclass
class TargetElement:
    element_id: str
    is_visible: bool | None = None


@dataclass(kw_only=True)
class ActionToggleVisibility(ActionBase):
    type: Literal['Action.ToggleVisibility']
    target_elements: list[TargetElement | str]


@dataclass(kw_only=True)
class ElementBase:
    id: str | None = None
    spacing: Spacing | None = None
    separator: bool | None = None
    is_visible: bool | None = None
    height: BlockElementHeight | None = None


@dataclass
class BackgroundImage:
    url: str
    fill_mode: ImageFillMode | None = None
    horizontal_alignment: HorizontalAlignment | None = None
    vertical_alignment: VerticalAlignment | None = None


@dataclass(kw_only=True)
class TextBlock(ElementBase):
    type: Literal['TextBlock']
    text: str
    color: Colors | None = None
    font_type: FontType | None = None
    horizontal_alignment: HorizontalAlignment | None = None
    is_subtle: bool | None = None
    max_lines: int | None = None
    size: FontSize | None = None
    weight: FontWeight | None = None
    wrap: bool | None = None
    style: TextBlockStyle | None = None


@dataclass(kw_only=True)
class TextRun:
    type: Literal['TextRun']
    text: str
    color: Colors | None = None
    font_type: FontType | None = None
    highlight: bool | None = None
    is_subtle: bool | None = None
    italic: bool | None = None
    size: FontSize | None = None
    strikethrough: bool | None = None
    underline: bool | None = None
    weight: FontWeight | None = None
    select_action: 'SelectAction | None' = None


@dataclass(kw_only=True)
class RichTextBlock(ElementBase):
    type: Literal['RichTextBlock']
    inlines: list[TextRun]
    horizontal_alignment: HorizontalAlignment | None = None


@dataclass(kw_only=True)
class Image(ElementBase):
    type: Literal['Image']
    url: str
    alt_text: str | None = None
    background_color: str | None = None
    height: str | None = None  # 'auto' | 'stretch' | '<n>px'
    width: str | None = None
    horizontal_alignment: HorizontalAlignment | None = None
    select_action: 'SelectAction | None' = None
    size: ImageSize | None = None
    style: ImageStyle | None = None


@dataclass(kw_only=True)
class ImageSet(ElementBase):
    type: Literal['ImageSet']
    images: list[Image]
    image_size: ImageSize | None = None


@dataclass
class Fact:
    title: str
    value: str


@dataclass(kw_only=True)
class FactSet(ElementBase):
    type: Literal['FactSet']
    facts: list[Fact]


@dataclass(kw_only=True)
class Container(ElementBase):
    type: Literal['Container']
    items: 'list[Element]'
    select_action: 'SelectAction | None' = None
    style: ContainerStyle | None = None
    vertical_content_alignment: VerticalAlignment | None = None
    bleed: bool | None = None
    background_image: BackgroundImage | str | None = None
    min_height: str | None = None
    rtl: bool | None = None


@dataclass(kw_only=True)
class Column(ElementBase):
    type: Literal['Column'] = 'Column'
    items: 'list[Element]' = field(default_factory=list)
    background_image: BackgroundImage | str | None = None
    bleed: bool | None = None
    min_height: str | None = None
    rtl: bool | None = None
    select_action: 'SelectAction | None' = None
    style: ContainerStyle | None = None
    vertical_content_alignment: VerticalAlignment | None = None
    width: int | str | None = None  # 'auto' | 'stretch' | weight (number or numeric string) | '<n>px'


@dataclass(kw_only=True)
class ColumnSet(ElementBase):
    type: Literal['ColumnSet']
    columns: list[Column] = field(default_factory=list)
    select_action: 'SelectAction | None' = None
    style: ContainerStyle | None = None
    bleed: bool | None = None
    min_height: str | None = None
    horizontal_alignment: HorizontalAlignment | None = None


@dataclass(kw_only=True)
class ActionSet(ElementBase):
    type: Literal['ActionSet']
    actions: 'list[Action]'


@dataclass
class TableColumnDefinition:
    width: int | str | None = None
    horizontal_cell_content_alignment: HorizontalAlignment | None = None
    vertical_cell_content_alignment: VerticalAlignment | None = None


@dataclass(kw_only=True)
class TableCell:
    type: Literal['TableCell'] = 'TableCell'
    items: 'list[Element] | None' = None
    select_action: 'SelectAction | None' = None
    style: ContainerStyle | None = None
    vertical_content_alignment: VerticalAlignment | None = None
    bleed: bool | None = None
    min_height: str | None = None
    rtl: bool | None = None


@dataclass(kw_only=True)
class TableRow:
    type: Literal['TableRow'] = 'TableRow'
    cells: list[TableCell]
    style: ContainerStyle | None = None
    spacing: Spacing | None = None
    horizontal_cell_content_alignment: HorizontalAlignment | None = None
    vertical_cell_content_alignment: VerticalAlignment | None = None


@dataclass(kw_only=True)
class Table(ElementBase):
    type: Literal['Table']
    columns: list[TableColumnDefinition] | None = None
    rows: list[TableRow] | None = None
    first_row_as_headers: bool | None = None
    show_grid_lines: bool | None = None
    grid_style: ContainerStyle | None = None
    horizontal_cell_content_alignment: HorizontalAlignment | None = None
    vertical_cell_content_alignment: VerticalAlignment | None = None


@dataclass(kw_only=True)
class InputBase(ElementBase):
    id: str
    label: str | None = None
    is_required: bool | None = None
    error_message: str | None = None
    label_position: InputLabelPosition | None = None
    label_width: str | None = None


@dataclass(kw_only=True)
class InputText(InputBase):
    type: Literal['Input.Text']
    is_multiline: bool | None = None
    max_length: int | None = None
    placeholder: str | None = None
    regex: str | None = None
    style: TextInputStyle | None = None
    inline_action: 'SelectAction | None' = None
    value: str | None = None


@dataclass(kw_only=True)
class InputNumber(InputBase):
    type: Literal['Input.Number']
    max: float | None = None
    min: float | None = None
    placeholder: str | None = None
    value: float | None = None


@dataclass(kw_only=True)
class InputDate(InputBase):
    type: Literal['Input.Date']
    max: date | None = None
    min: date | None = None
    placeholder: str | None = None
    value: date | None = None


@dataclass(kw_only=True)
class InputTime(InputBase):
    type: Literal['Input.Time']
    max: time | None = None
    min: time | None = None
    placeholder: str | None = None
    value: time | None = None


@dataclass(kw_only=True)
class InputToggle(InputBase):
    type: Literal['Input.Toggle']
    title: str
    value: str | None = None
    value_off: str | None = None
    value_on: str | None = None
    wrap: bool | None = None


@dataclass
class Choice:
    title: str
    value: str


@dataclass(kw_only=True)
class InputChoiceSet(InputBase):
    type: Literal['Input.ChoiceSet']
    choices: list[Choice] = field(default_factory=list)
    is_multi_select: bool | None = None
    style: ChoiceInputStyle | None = None
    value: str | None = None
    placeholder: str | None = None
    wrap: bool | None = None


@dataclass(kw_only=True)
class AdaptiveCard:
    type: Literal['AdaptiveCard']
    schema: Annotated[str | None, Alias('$schema')] = None
    version: str | None = None
    body: 'list[Element] | None' = None
    actions: 'list[Action] | None' = None
    select_action: 'SelectAction | None' = None
    fallback_text: str | None = None
    background_image: BackgroundImage | str | None = None
    min_height: str | None = None
    rtl: bool | None = None
    speak: str | None = None
    lang: str | None = None
    vertical_content_alignment: VerticalAlignment | None = None


Action = Annotated[
    ActionOpenUrl | ActionSubmit | ActionExecute | ActionShowCard | ActionToggleVisibility,
    Discriminator('type'),
]
# ISelectAction: any action except Action.ShowCard.
SelectAction = Annotated[
    ActionOpenUrl | ActionSubmit | ActionExecute | ActionToggleVisibility,
    Discriminator('type'),
]
Element = Annotated[
    TextBlock
    | RichTextBlock
    | Image
    | ImageSet
    | FactSet
    | Container
    | ColumnSet
    | ActionSet
    | Table
    | InputText
    | InputNumber
    | InputDate
    | InputTime
    | InputToggle
    | InputChoiceSet,
    Discriminator('type'),
]
