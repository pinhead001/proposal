from typing import Annotated

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.config import MAX_PROPOSAL_TEXT_CHARS, MAX_RFP_LENGTH

MAX_SECTIONS = 25
MAX_SECTION_TITLE_CHARS = 200
MAX_SECTION_CONTENT_CHARS = 100_000
MAX_INSTRUCTION_CHARS = 5_000
MAX_PROPOSAL_TEXTS = 20
MAX_CLIENT_NAME_CHARS = 200

RfpText = Annotated[str, Field(min_length=1, max_length=MAX_RFP_LENGTH)]
SectionTitle = Annotated[str, Field(min_length=1, max_length=MAX_SECTION_TITLE_CHARS)]
SectionContent = Annotated[str, Field(max_length=MAX_SECTION_CONTENT_CHARS)]


class SectionResponse(BaseModel):
    title: SectionTitle
    content: SectionContent


class PipelineRequest(BaseModel):
    rfp_text: RfpText = Field(..., description="The RFP text to respond to")
    proposal_texts: list[str] | None = Field(
        None,
        max_length=MAX_PROPOSAL_TEXTS,
        description="Past proposal texts for style analysis (optional if proposals were uploaded)",
    )
    sections: list[SectionTitle] | None = Field(
        None,
        min_length=1,
        max_length=MAX_SECTIONS,
        description="Custom list of section titles to generate (uses defaults if omitted)",
    )

    @model_validator(mode="after")
    def check_proposal_size(self) -> "PipelineRequest":
        total = sum(len(text) for text in self.proposal_texts or [])
        if total > MAX_PROPOSAL_TEXT_CHARS:
            raise ValueError(
                f"proposal_texts total {total:,} characters; the limit is {MAX_PROPOSAL_TEXT_CHARS:,}"
            )
        return self


class PipelineResponse(BaseModel):
    sections: list[SectionResponse]


class ExportRequest(BaseModel):
    sections: list[SectionResponse] = Field(
        ..., min_length=1, max_length=MAX_SECTIONS, description="Proposal sections to export"
    )
    client_name: str | None = Field(
        None, max_length=MAX_CLIENT_NAME_CHARS, description="Shown on the title page and in the file name"
    )

    @field_validator("client_name")
    @classmethod
    def blank_client_name_is_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = " ".join(value.split())
        return stripped or None


class SaveProposalRequest(BaseModel):
    rfp_text: RfpText
    sections: list[SectionResponse] = Field(..., max_length=MAX_SECTIONS)


class SaveProposalResponse(BaseModel):
    id: int
    message: str


class RegenerateRequest(BaseModel):
    section_title: SectionTitle
    rfp_text: RfpText
    instructions: str = Field("", max_length=MAX_INSTRUCTION_CHARS)
    current_content: SectionContent = ""
    other_sections: list[SectionResponse] = Field(
        default_factory=list,
        max_length=MAX_SECTIONS,
        description="The proposal's other sections, so the rewrite stays consistent with them",
    )


class AvailableSectionsResponse(BaseModel):
    sections: list[str]


class UploadResponse(BaseModel):
    message: str
    file_count: int


class HealthResponse(BaseModel):
    status: str
    llm_provider: str
    auth_required: bool
    max_upload_size_mb: int
