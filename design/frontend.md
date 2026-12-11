# Design of the frontend

The main screen of the application is divided in two halves:

- The main application window on the left, with a default width of 2/3rds of the screen
- A chat screen on the right, which allows personalised help to be provided throughout the entire process of managing an administrative communication (Chat, in catalan "Parla amb l'Agent").

The main application window contains two tabs:

- On the one hand, the tab where the flow of managing a process happens (Workspace, in catalan "Espai de Treball")
- On the other hand, the tab where the personal data vault is stored (Vault, in catalan "Dipòsit de Dades").

## Design of the Vault


## Design of the Workplace

The application should show a list of all possible processes with the administration. This is extracted from a public JSON provided by GenCat itself [here](https://analisi.transparenciacatalunya.cat/api/views/mpt8-vn6c.json). The list should be categorised as a tree depending on the categories provided by GenCat itself.

## Design of the Chat

**The most important design aspect is that the chat is always synced with the context of the Workplace**. In each process, the chat can automatically modify specific aspects of the 

## Digest workflow (Optional)

[OpenAI Privacy filter](https://openai.com/ca-ES/index/introducing-openai-privacy-filter/)

[PII Redactor](https://huggingface.co/Horizon-Labs/pii-redactor-small)