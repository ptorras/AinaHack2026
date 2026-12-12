// TEMPORARY demo (#50): a canned chat answer with real GenCat forms, one per fill channel, so the
// web / PDF / DOCX use cases can be tested in the app before the chat agent (#20) and the
// procedure view (#23) exist. Delete this folder once real answers render procedures and forms.
// Sample files live in public/demo/ (blank copies of the official forms).
import type { ChatMessage } from "../../api/types";

export interface DemoForm {
  kind: "web" | "pdf" | "docx";
  title: string;
  note: string;
  // viewer: open in the Workspace PDF viewer. analyse: upload, inspect and show the field → key plan (#64).
  // embed: try to show the page inside the app, in the Workspace web view (#116).
  // word: download it for Word, where the add-in carries on (#106).
  open: { label: string; href: string; viewer?: boolean; analyse?: boolean; embed?: boolean; word?: boolean }[];
  source?: string;
}

export interface DemoProcedure {
  title: string;
  description: string;
  page?: string;
  form: DemoForm;
}

export type DemoMessage = ChatMessage & { demo?: DemoProcedure[] };

export const demoQuestion = "Vull presentar una sol·licitud a la Generalitat. Quins formularis he d'emplenar?";

const PETICIO_GENERICA = "https://web.gencat.cat/ca/seu-electronica/tramitacio/10124-peticio-generica-";

export const demoProcedures: DemoProcedure[] = [
  {
    title: "Petició genèrica",
    description:
      "Per presentar una sol·licitud quan no hi ha cap formulari específic per al tràmit. Es fa en línia.",
    page: PETICIO_GENERICA,
    form: {
      kind: "web",
      title: "Formulari web",
      note: "El real demana identificació a ovt.gencat.cat. Per provar l'extensió, fes servir el formulari de prova local (make dev-mock).",
      open: [
        {
          label: "Obre el formulari en línia",
          href: "https://ovt.gencat.cat/gsitgf/AppJava/traint/renderitzar.do?reqCode=inicial&set-locale=ca_ES&idioma=ca_ES&idServei=ING001HTML",
        },
        { label: "Fitxa del tràmit dins l'app", href: PETICIO_GENERICA, embed: true },
        {
          label: "Formulari en línia dins l'app",
          href: "https://ovt.gencat.cat/gsitgf/AppJava/traint/renderitzar.do?reqCode=inicial&set-locale=ca_ES&idioma=ca_ES&idServei=ING001HTML",
          embed: true,
        },
        { label: "Formulari de prova local", href: "http://localhost:8080/" },
      ],
    },
  },
  {
    title: "Subvencions per a la capitalització de cooperatives i societats laborals (Línia Capitalcoop)",
    description: "Ajut per a aportacions al capital social de cooperatives i societats laborals.",
    form: {
      kind: "pdf",
      title: "Sol·licitud en PDF (XFA)",
      note: "Formulari XFA de la Generalitat: el servidor no el pot emplenar, s'obre al visor pdf.js de l'Espai de Treball.",
      open: [
        { label: "Sol·licitud Capitalcoop", href: "/demo/capitalcoop-sollicitud.pdf", viewer: true },
        { label: "PDF de prova (AcroForm)", href: "/demo/test-acroform.pdf", viewer: true },
      ],
    },
  },
  {
    title: "Subvencions per a l'organització a Catalunya de festivals i mostres audiovisuals",
    description: "Ajuts de l'ICEC per preparar, celebrar i difondre festivals i mostres audiovisuals.",
    page: "https://cultura.gencat.cat/ca/tramits/tramits-temes/Subvencions-a-lorganitzacio-a-Catalunya-de-festivals-i-mostres-audiovisuals-aixi-com-la-seva-promocio-i-difusio?moda=1",
    form: {
      kind: "docx",
      title: "Memòria del festival o mostra (Word)",
      note: "Document Word amb 25 controls de contingut que s'han d'emplenar.",
      open: [
        { label: "Obre a Word", href: "/demo/TEC038_memoriaM1_2026.docx", word: true },
        { label: "Descarrega el Word", href: "/demo/TEC038_memoriaM1_2026.docx" },
        { label: "Analitza els camps", href: "/demo/TEC038_memoriaM1_2026.docx", analyse: true },
      ],
      source:
        "https://www.accio.gencat.cat/web/shared/OVT/Departaments/CLT/ICEC/Documents/AUDIOVISUAL/TEC038_memoriaM1_2026.docx",
    },
  },
];

export function demoAnswer(): DemoMessage {
  return {
    role: "assistant",
    content:
      "Depèn del tràmit. Aquí tens tres exemples reals, un per a cada tipus de formulari: web, PDF i Word.",
    demo: demoProcedures,
  };
}
