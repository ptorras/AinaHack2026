// Workspace view for a server-inspected form (DOCX, #64): the fill panel, full width. There is no
// live document to jump to, so rows have no "go to field" action.
import type { FormField, FormRef } from "../../api/types";
import { t } from "../../i18n/ca";
import { FillPanel } from "./FillPanel";

export function FormMappingView({
  title,
  form,
  fields,
  onClose,
}: {
  title: string;
  form: FormRef;
  fields: FormField[];
  onClose: () => void;
}) {
  return (
    <div className="pdf-viewer">
      <div className="pdf-toolbar">
        <strong className="pdf-title">{title}</strong>
        <span className="pdf-kind">{form.kind.toUpperCase()}</span>
        <span className="spacer" />
        <button onClick={onClose} aria-label={t.mapClose}>✕</button>
      </div>
      <div className="fill-full">
        <FillPanel title={title} form={form} fields={fields} />
      </div>
    </div>
  );
}
