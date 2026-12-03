from enum import Enum
from typing import Literal


class MetadataFormat(Enum):
    CODEMETA = "codemeta.json"
    SOFTWARE_METADATA = "software-metadata"
    COLLECTED_SOFTWARE_METADATA = "collected-software-metadata"
    CFF = "cff"
    DATACITE_JSON = "datacite.json"
    DATACITE_XML = "datacite.xml"

    @property
    def names(self) -> tuple[str, ...]:
        if self.value.endswith(".json"):
            return self.value.removesuffix(".json"), self.value
        return (self.value,)


InputFormat = Literal[
    MetadataFormat.CODEMETA,
    MetadataFormat.SOFTWARE_METADATA,
    MetadataFormat.COLLECTED_SOFTWARE_METADATA,
]
_INPUT_FORMATS: tuple[InputFormat, ...] = (
    MetadataFormat.CODEMETA,
    MetadataFormat.SOFTWARE_METADATA,
    MetadataFormat.COLLECTED_SOFTWARE_METADATA,
)
SOURCE_FORMATS = {name: fmt for fmt in _INPUT_FORMATS for name in fmt.names}


class SoftwareMetadataVersion(Enum):
    V1 = "1"


class CodeMetaVersion(Enum):
    V2_0 = "2.0"
    V3_0 = "3.0"
    V4_0 = "4.0"


class CffVersion(Enum):
    V1_2_0 = "1.2.0"


class DataCiteVersion(Enum):
    V4_5 = "4.5"
    V4_6 = "4.6"
    V4_7 = "4.7"
