// Input for one form field, typed by its field_type. Trusted UI only: the value goes to the fill
// store, never to the chat or the agent (D7).
import type { FormField } from "../../api/types";
import { t } from "../../i18n/ca";

export function FieldInput({
  id,
  field,
  value,
  disabled,
  onChange,
  onCommit,
  onFocus,
}: {
  id: string;
  field: FormField;
  value: string;
  disabled?: boolean;
  onChange: (v: string) => void;
  onCommit: (v: string) => void; // blur/Enter for text, every change for choices
  onFocus?: () => void;
}) {
  const options = field.options ?? [];
  const common = { id, disabled, onFocus };
  const choose = (v: string) => {
    onChange(v);
    onCommit(v);
  };
  if ((field.field_type === "select" || field.field_type === "radio") && options.length) {
    return (
      <select {...common} value={value} onChange={(e) => choose(e.target.value)}>
        <option value="">{t.fillChoose}</option>
        {options.map((o) => (
          <option key={o} value={o}>{o}</option>
        ))}
      </select>
    );
  }
  if (field.field_type === "checkbox") {
    return (
      <select {...common} value={value} onChange={(e) => choose(e.target.value)}>
        <option value="">{t.fillChoose}</option>
        <option value="true">{t.fillYes}</option>
        <option value="false">{t.fillNo}</option>
      </select>
    );
  }
  if (field.field_type === "file") return <span className="hint">{t.fillFileUnsupported}</span>;
  return (
    <input
      {...common}
      autoComplete="off"
      type={field.field_type === "date" ? "date" : field.field_type === "number" ? "number" : "text"}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      onBlur={(e) => onCommit(e.target.value)}
      onKeyDown={(e) => e.key === "Enter" && (e.currentTarget as HTMLInputElement).blur()}
    />
  );
}
