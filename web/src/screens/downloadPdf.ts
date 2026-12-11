import { errorMessage } from "../api";
import { deckPdf } from "../client/sdk.gen";

function fileName(header: string | null, fallback: string) {
  const star = header?.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  return star === undefined ? fallback : decodeURIComponent(star);
}

/** Download the deck's PDF as saved; the problem to show when it can't be made, else `null`. */
export async function downloadPdf(deckId: number, deckName: string): Promise<string | null> {
  const { data, error, response } = await deckPdf({ path: { deck_id: deckId } });
  if (data === undefined) return errorMessage(error);
  const link = document.createElement("a");
  link.href = URL.createObjectURL(data as Blob);
  link.download = fileName(response?.headers.get("content-disposition") ?? null, `${deckName}.pdf`);
  link.click();
  URL.revokeObjectURL(link.href);
  return null;
}
