from enum import Enum


class SourceFormat(Enum):
    CODEMETA = "codemeta"
    SOFTWARE_METADATA = "software-metadata"
    COLLECTED_SOFTWARE_METADATA = "collected-software-metadata"


class SoftwareMetadataVersion(Enum):
    V1 = "1"


class CodeMetaVersion(Enum):
    V3_0 = "3.0"


class CffVersion(Enum):
    V1_2_0 = "1.2.0"


class DataCiteVersion(Enum):
    V4_5 = "4.5"
    V4_6 = "4.6"
