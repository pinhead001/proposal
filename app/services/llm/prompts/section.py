def _format_sections(sections: list[dict]) -> str:
    blocks = [
        f'\n<section title="{s["title"]}">\n{s["content"]}\n</section>'
        for s in sections
    ]
    return "".join(blocks)


def _guidelines(section: str, style_source: str) -> str:
    return f"""Write the "{section}" section following these guidelines:
- Match the tone, voice, and style from the {style_source}
- Address relevant RFP requirements for this section
- Be specific and include concrete details where possible
- Use professional language appropriate for a formal proposal
- Ensure consistency with any previously written sections
- Aim for comprehensive coverage while remaining concise

Return only the section content, without the section title header."""


def build_section_request(section: str) -> str:
    """Ask for the next section in a conversation that already holds the RFP, style analysis and outline."""
    return f"""You are now an expert proposal writer, writing the proposal outlined above one section at a time.

{_guidelines(section, "style analysis")}"""


def build_section_prompt(
    section: str,
    analysis: str,
    rfp_text: str,
    prior_sections: list[dict] | None = None,
) -> str:
    """A stand-alone prompt for one section, used to regenerate it."""
    context = ""
    if prior_sections:
        context = (
            "\n<previously_written_sections>"
            + _format_sections(prior_sections)
            + "\n</previously_written_sections>\n"
        )

    return f"""You are an expert proposal writer. Write the "{section}" section of a government/business proposal.

<rfp_requirements>
{rfp_text}
</rfp_requirements>

<style_guide>
{analysis}
</style_guide>
{context}

{_guidelines(section, "style guide")}"""


def build_regenerate_prompt(
    section: str,
    analysis: str,
    rfp_text: str,
    instructions: str = "",
    current_content: str = "",
    other_sections: list[dict] | None = None,
) -> str:
    parts = [build_section_prompt(section, analysis, rfp_text, prior_sections=other_sections)]
    if current_content:
        parts.append(f"\n\n<current_draft>\n{current_content}\n</current_draft>")
    if instructions:
        parts.append(f"\n\n<refinement_instructions>\n{instructions}\n</refinement_instructions>")
    if current_content or instructions:
        parts.append(
            "\n\nRewrite the current draft of this section, applying the refinement "
            "instructions and keeping it consistent with the other sections."
        )
    return "".join(parts)
