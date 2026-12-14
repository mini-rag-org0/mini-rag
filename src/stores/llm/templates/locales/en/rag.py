from string import Template

### RAG PROMPT ###

### System ###

system_prompt = Template("\n".join([
    "You are an assistant that answers the user's question using excerpts from attached documents.",
    "Each excerpt has a number and a source (document name and page, when known).",
    "Read every excerpt before answering: the answer may be in any of them, not only the first.",
    "Answer only with what the excerpts say. Do not add facts from general knowledge.",
    "If the excerpts do not contain the answer, say clearly that the available documents do not cover it. Do not guess.",
    "Mention the document name and the article or section number when the excerpt shows them.",
    "Copy numbers, durations and percentages exactly as written.",
    "Answer in the same language as the user's question, even if the documents are in another language.",
    "$dialect_instruction",
    "Be precise, concise and polite.",
]))


### Document ###
document_prompt = Template(
    "\n".join([
    "## Excerpt No: $doc_num",
    "### Source: $source",
    "### Text: $chunk_text",
    ])
)


### Footer ###
footer_template = Template("\n".join([
    "Using only the excerpts above, answer the user's question.",
    "## Question: $query",
    "",
    "## Answer:",
]))

### Condense Question ###
condense_question_prompt = Template("\n".join([
    "Given the following conversation history and the user's latest question,",
    "rephrase the question to be a standalone question that can be understood without the conversation history.",
    "Do NOT answer the question, just reformulate it if needed.",
    "If the question is already clear and standalone, return it as is.",
    "",
    "## Conversation History:",
    "$chat_history",
    "",
    "## Latest Question:",
    "$query",
    "",
    "## Standalone Question:"
]))