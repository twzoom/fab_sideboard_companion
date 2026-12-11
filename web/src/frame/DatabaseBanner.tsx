import type { StatusOut } from "../client/types.gen";
import classes from "./Frame.module.css";

/** Also the screenshot script's proof that it runs on a test database (a test compares them). */
export const TEST_DB_BANNER = "Test database: emptied every time the app starts.";
export const COPY_DB_BANNER = "Copy of your database: changes are thrown away when the app stops.";

const BANNERS: Record<string, [string, string]> = {
  test: [TEST_DB_BANNER, "Nothing here touches your deck library."],
  copy: [COPY_DB_BANNER, "Your own database is not changed."],
};

/** Says that the app runs on a throwaway database; nothing on the user's own. */
export function DatabaseBanner({ status }: { status: StatusOut }) {
  const banner = BANNERS[status.database];
  if (banner === undefined) return null;
  const [title, detail] = banner;
  return (
    <div className={classes.banner}>
      <b>{title}</b> {detail} {status.note}
    </div>
  );
}
