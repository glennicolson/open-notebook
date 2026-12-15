# Knowledge Graph

A notebook can have a knowledge graph: the people, organizations, places, concepts and other **entities** in its sources, and the **relations** between them. The AI builds it by reading the sources once. Notebook chat can then use it to find passages that plain search misses, such as every passage about someone mentioned by name in only some of them, or passages linked through a shared entity.

---

## Build the graph

1. Open the notebook and click **Knowledge graph** in the header.
2. Click **Build graph**. The build runs in the background; the dialog shows **Reading passages: N of M** while it works. You can close the dialog and come back.
3. When it finishes, the dialog shows how many entities and relations were found, a picture of the graph and a searchable list of entities. Click an entity to see its description and its connections; click a connection to move to that entity.

What a build needs:

- **Embedded sources.** The graph is built from the same passages (chunks) that vector search uses, so a source must have been embedded. Sources that are still processing are picked up by the next update.
- **A Transformation Model** (or the Chat Model if none is set), under **Settings → Models**. Without one the build fails with a message saying so.
- **The background worker.** If the dialog keeps saying **Waiting for the background worker…**, the worker is not running; see [Troubleshooting](../6-TROUBLESHOOTING/index.md).
- An **Embedding Model** is optional. When one is set, entities also get an embedding, so a question can match an entity by meaning and not only by its words.

### Update, rebuild, delete

- **Update graph** reads only the passages it has not read yet: new sources, and sources whose text changed. Run it after adding sources. The dialog tells you how many passages are not in the graph yet.
- **Rebuild** clears the graph and reads every passage again, for example after you changed the Transformation Model.
- **Delete graph** removes the entities and relations. Your sources are not touched. A build that is running stops.

The graph is deleted with its notebook. When you delete a source, its links in the graph go with it, and entities only that source mentioned are dropped at the next update.

---

## Time and cost

A build sends **every passage** of the notebook's sources to the Transformation Model, one call per passage. A passage is about 400 tokens, and each answer is up to about 2,000 tokens. A notebook with 300 passages therefore makes 300 model calls. With a cloud provider that costs tokens; with a local model it takes time (minutes to hours, depending on the model and the machine).

To keep one run bounded, a build reads at most **400 passages**. If a notebook has more, the dialog says how many are left: click **Update graph** again to continue where it stopped. A passage the model could not read (an error, or an answer that was not usable) is skipped and tried again at the next update; the dialog shows how many were skipped.

In [local-only mode](../5-CONFIGURATION/privacy.md#local-only-mode) the build uses your local models like any other feature, and fails with a message if the Transformation Model is not local.

---

## Graph mode in chat

Choose **Knowledge graph** under *How the answer gets its context* in the notebook's chat settings (see [How Chat Answers](chat-answer-settings.md)). When a notebook's chat retrieves passages through the graph:

1. The words of your question are matched against entity names and descriptions (and, with an embedding model, against entity embeddings), and against the keywords and descriptions of relations.
2. The passages that mention the matching entities, the entities directly connected to them, and the two ends of matching relations are collected and ranked: a passage reached by several matches ranks higher, and entities mentioned almost everywhere count a little less than specific ones.
3. The best passages go to the chat model like any other retrieved passage, with their citations, together with a few short graph facts ("A —[keywords]→ B: description") that help it connect them.

Matching your question needs no language-model call (only an embedding of the question, when entities have embeddings), so graph mode is about as fast as search. It works best for questions about named things and how they relate ("What did Babbage and Lovelace work on together?"). For questions that use none of the words in your sources, vector or hybrid retrieval does better. If a notebook has no graph yet, graph mode finds nothing until you build one.

---

## What leaves your machine

Building sends each passage's text and its source's title to the Transformation Model's provider. Answering a question in graph mode sends nothing extra, except the question to the Embedding Model's provider when entities have embeddings; the matching itself happens in your database. Nothing is sent when you open the dialog or look at the graph.
