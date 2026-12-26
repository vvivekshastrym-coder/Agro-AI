import { tr } from "../lib/tr";
import { useNavigate } from "react-router-dom";
import { Icon } from "./Icon";

/** Back button and title used by the inner screens in the app design. */
export function PageHeader({ title }: { title: string }) {
  const navigate = useNavigate();
  return (
    <div className="flex items-center gap-3">
      <button type="button" onClick={() => navigate(-1)} aria-label={tr("Back")} className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full border border-line bg-white">
        <Icon name="chevron" className="rotate-180" />
      </button>
      <h1 className="font-display text-lg font-bold">{title}</h1>
    </div>
  );
}
