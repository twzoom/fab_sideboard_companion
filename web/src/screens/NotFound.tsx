import { Text } from "@mantine/core";
import classes from "../frame/Frame.module.css";
import { LinkButton } from "../frame/links";

export function NotFound() {
  return (
    <main className={classes.content}>
      <Text mb="md">There is no such page.</Text>
      <LinkButton to="/decks">Back to Decks</LinkButton>
    </main>
  );
}
