import { Fragment } from "react";
import type { TagFormulaInput as TagFormula, TagsOut } from "../client/types.gen";
import classes from "./Deck.module.css";

/** How the tags read, those named by a formula that no card has now included. */
export function tagLabels(tags: TagsOut): Map<string, string> {
  const named = [...tags.combined.flatMap((c) => c.missing), ...tags.formula_options];
  return new Map(named.map((option) => [option.tag, option.label]));
}

/** A formula to read: tags joined by AND or OR, a group in brackets. */
export function FormulaText({
  formula,
  labels,
}: {
  formula: TagFormula;
  labels: Map<string, string>;
}) {
  return formula.parts.map((part, at) => (
    <Fragment key={typeof part === "string" ? part : JSON.stringify(part)}>
      {at > 0 && (
        <>
          {" "}
          <span className={classes.operator}>{formula.op === "all" ? "AND" : "OR"}</span>{" "}
        </>
      )}
      {typeof part === "string" ? (
        (labels.get(part) ?? part)
      ) : (
        <>
          (<FormulaText formula={part} labels={labels} />)
        </>
      )}
    </Fragment>
  ));
}
