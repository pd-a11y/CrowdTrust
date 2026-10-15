# factcheck/ — Post retrieval, relevance gate, fact-check lookup (F3, F4)

Owner: Fact-Check Lead. Milestones 010 and 014.

- **Post retrieval.** Reads the text, author and date of a post from its link. When a link cannot be read, the user pastes the text instead.
- **Relevance gate.** Only English posts that make a checkable factual claim are scored. Other posts get "No checkable claim", with a "Check anyway" option. Evaluated on CheckThat! 2022 Task 1B (English) and a small set of non-news texts.
- **Fact-check lookup.** Google Fact Check Tools API (`claims:search`, v1alpha1). A verdict applies only when the post supports the checked claim. Results are cached, and posts without a match are rechecked daily for a set period.
