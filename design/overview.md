# Project: Secure system to auto-fill bureaucratic forms

The framing of the project is to help people interact with the public administration using agentic systems. The key aspects are:

- Guaranteeing safe and secure access to private data. We want to design a password manger-like vault where users store their personal data (potentially with expiry dates and other tools) and then an MCP to give models access to this information without having this info appear on their context.
- Making interactions with the administration impersonal, unbiased and democratic.
- Finding the bureaucratic processes and being able to interact with the agent to find the right process.
- (Optional) Add speech to the equation.

## Flow

1. As a user, I want to look for a specific process. A RAG search allows finding each process using natural language if necessary, but it should also be possible to use traditional filters.
2. Once the desired process is found, a list of steps that need to be taken in order to achieve that goal should be shown. The UI should show a flow diagram with each of the steps that need to be taken and a list of documents required for each step. These documents might be
   1. Forms that need to be filled. These might be browser forms, pdfs, docxs or similar. Browser forms should be interacted with using a browser extension that asks for permission before intervening on the page. Document-based forms can be filled locally, with a posterior showing of the exact places where those documents need to be sent.
   2. Documents that should be presented. These might be already filled forms, scans of documents, personal pictures, etc. In that case, the UI should show _where_ those documents need to be sent.
   3. There are steps that involve in-place communication with the administration. These steps should be informed to the user, but no further action required. Inform the user of all requirements and potential restrictions if they exist and the regulations around it in the UI.
3. In those cases that a form is involved, an agentic system can assist the user to fill it automatically. This automatic filling is to be performed using a private vault contained in the app. This private vault contains info from previous processes and (potentially, in the future) information extracted from documents provided by the user.
   1. If the required entry in the current form is not present in the vault, the system should prompt the user to introduce it. The datum should be stored in the vault accordingly.
   2. If the entry in the form is present in the vault, it should be inserted automatically. The user should be asked consent to do so and they should be informed of the full list of registers that are to be inserted. This info must NEVER be made public to the model; the architecture of the application must use generic registers to the agent that handles the manipulation of the document in such a way that private data never appears on its context.
   3. In those cases where the form is online, we want to build a browser extension that allows the insertion/erasure of data as needed. Agents must not directly have access to any private info, everything should be handled via code.
   4. Similarly, interacting with word, excel and similar files, will happen via an intermediary extension.
4. (Optional) The system can also ingest personal information from existing, pre-filled documents. The documents should be anonimised on a first pass using privacy-oriented models ([OpenAI Privacy filter](https://openai.com/ca-ES/index/introducing-openai-privacy-filter/) or [PII Redactor](https://huggingface.co/Horizon-Labs/pii-redactor-small) for instance running locally)  so the information never leaks to the context of the API-based LLM. Then, the documents are processed to detect relevant fields and the original pieces of info are recovered back.

## System architecture

The core component of the system is a local webapp with an internal backend server. The backend handles access to the local sources of data (the vault, the documents, the list of bureaucratic processes, etc), whereas the UI handles the different interactions with the user. A collection of Office/Browser extensions handle the interaction with the documents that use those systems, whereas pdf documents can be handled using the tools of the browser in the webapp.

## Design of the backend

The backend must:

- Provide the list of processes.
- For a given process, provide the graph of actions to take by the user to fulfill it.
- Provide a list of available keys on the vault and its natural language description.
  - We should try to avoid leaking personal data by either presence of info or by the descriptions.
- Provide a way of updating keys on the vault given the correct user password/permission system.
- Provide the secret data given user consent.
- Provide access to the UI to the different files. Download or index them, if necessary.

The vault should be encrypted on disk. If possible, it might make sense to use the host server key vault to do so.

The implementation of the server could use FastAPI. The database system to store the personal data vault could be a SQLite database, accessed via SQLAlchemy. The database should be simple; for each datum there should be a field with the info itself, a key for that datum, the date it was entered, an expiry date if it exists and a natural language description a model could use to further understand that datum.

The backend is the one that should coordinate the calls to the different agents involved in the process. We will be using models provided in the API [here](https://hackathon-api.applied-intelligence.bsc.es/v1). We have an API key that should be provided via a .env file. In principle, we will need agentic systems using OpenAPI-like endpoints. In the API, we have Prelude and ALIA40B. For the anonimisation step, we might locally deploy the models shown in the digestion step below.

## Design of the frontend

The main screen of the application is divided in two halves:

- The main application window on the left, with a default width of 2/3rds of the screen
- A chat screen on the right, which allows personalised help to be provided throughout the entire process of managing an administrative communication (Chat, in catalan "Parla amb l'Agent").

The main application window contains two tabs:

- On the one hand, the tab where the flow of managing a process happens (Workspace, in catalan "Espai de Treball")
- On the other hand, the tab where the personal data vault is stored (Vault, in catalan "Dipòsit de Dades").

### Workspace screen

The application should show a list of all possible processes with the administration. This is extracted from a public JSON provided by GenCat itself [here](https://analisi.transparenciacatalunya.cat/api/views/mpt8-vn6c.json). The list should be categorised as a tree depending on the categories provided by GenCat itself.

Once a process is selected, a flowchart with all of the steps required to complete it should be shown. The specific steps to follow are the ones on the overview.

### Chat screen

**The most important design aspect is that the chat is always synced with the context of the Workplace**. In each process, the chat can automatically modify specific aspects of the data presented on the workspace, whereas the chat should show only those messages relevant to the specific step in the workspace currently shown.

### Vault screen

The vault should be a database-like view, similar to Zotero or KeePass, where all of the keys of the database and their description should be shown. There should be controls to perform simple CRUD applications, the data itself should not be visible unless permission is given and there should be filters and sorting tools to show the desired fields.

Ideally, and especially if the document ingestion tool is developed, we would like to be able to also insert documents in the vault. If there are pieces of information that have been extracted from certain documents, it would be nice to show its provenance. Every time a document is filled using the tool, the document can be incorporated into the vault, as well as the data that it contains.