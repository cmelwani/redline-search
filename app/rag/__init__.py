"""Answer questions about a document: retrieval-augmented generation (RAG).

    question -> passages.py: find the clauses most likely to answer it
             -> answer.py: Claude answers from those clauses only, quoting them
             -> every quote is checked against the document and placed in it

service.py wires these to the document store; app/api/ask.py serves them.
The search settings come from the retrieval test (scripts/eval_retrieval.py),
which runs this same code against lawyer-labelled contracts.

Needs requirements-rag.txt (numpy, sentence-transformers, PyTorch) and
Anthropic API credentials; the rest of the app works without either.
"""
