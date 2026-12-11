import { useQuery } from "@tanstack/react-query";
import { iconsOptions } from "../client/@tanstack/react-query.gen";

/**
 * An equipment or weapon icon by name (`ZoneLineOut.icon`, `domain/icons.py`); the art is
 * fetched once, so until it is there the icon is an empty box of the same size.
 */
export function Icon({ name, size = 18 }: { name: string; size?: number }) {
  const { data } = useQuery({ ...iconsOptions(), staleTime: Number.POSITIVE_INFINITY });
  if (data === undefined) return <span style={{ width: size, height: size, flex: "none" }} />;
  const path = data.paths[name] ?? data.paths[data.fallback];
  return (
    <svg
      width={size}
      height={size}
      viewBox={data.view_box}
      fill="currentColor"
      role="img"
      aria-label={name}
      style={{ flex: "none" }}
    >
      <title>{name}</title>
      <path d={path} />
    </svg>
  );
}
