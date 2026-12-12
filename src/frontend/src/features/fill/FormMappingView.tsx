// Workspace view for a server-inspected form (DOCX, #64). There is no live document to show or jump
// to: the fields are in the side panel (#126), this view only names the form.
import type { FormField, FormRef } from "../../api/types";
import { t } from "../../i18n/ca";
import { useWorkspace } from "../../state/workspace";
import { useFillSession } from "./useFillSession";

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
  const setSideView = useWorkspace((s) => s.setSideView);
  useFillSession(title, form, fields);
  return (
    <div className="pdf-viewer">
      <div className="pdf-toolbar">
        <strong className="pdf-title">{title}</strong>
        <span className="pdf-kind">{form.kind.toUpperCase()}</span>
        <span className="spacer" />
        <button onClick={onClose} aria-label={t.mapClose}>✕</button>
      </div>
      <div className="fill-full">
        <p className="hint">{fields.length ? t.mapFieldsInPanel(fields.length) : t.mapNoFields}</p>
        {fields.length > 0 && (
          <button className="primary" onClick={() => setSideView("fields")}>{t.sideShowFields}</button>
        )}
      </div>
    </div>
  );
}
