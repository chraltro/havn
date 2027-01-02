import { createContext, useContext, type RefObject } from "react";
import type { useAsking } from "../pages/useAsking";
import type { Home } from "../types";

/** The first board: the front page. */
export const FRONT = "front";

export interface Tab {
  /** FRONT, or the dashboard's own id. */
  key: string;
  name: string;
  path: string;
}

export interface About {
  label: string;
  ask: () => void;
}

export interface Boards {
  tabs: Tab[];
  /** The dashboard on the first board, `null` when it has none, and undefined until that is known. */
  front: string | null | undefined;
  /** May make a dashboard. */
  build: boolean;
  /** One for the whole view, so that a question kept for when the network is back is sent once. */
  asking: ReturnType<typeof useAsking>;
  /** What the front page last read: who may do what, and what there is. */
  tell: (home: Home) => void;
  /** The names over the boards, or which one is first, have changed. */
  renamed: () => unknown;
  /** Where the period of the board that is shown stands, at the top of the window. */
  period: HTMLElement | null;
  /** Moves the line under the names: 1.5 is halfway from the second to the third. */
  follow: RefObject<((place: number) => void) | null>;
  /** Goes to a board, while the boards are on the page. */
  go: RefObject<((key: string) => void) | null>;
  /** One of them is being changed: there is nothing beside it to go to. */
  still: boolean;
  setStill: (still: boolean) => void;
  /** What a page is asked about itself. The bar at the bottom of a phone has it in place of the question about everything. */
  setAbout: (about: About | null) => void;
}

/** Set while the view is drawn as boards; null in the look from before, where every part draws itself as it did. */
export const BoardsContext = createContext<Boards | null>(null);
export const useBoards = () => useContext(BoardsContext);

/** Set inside a board: whether it is the one that is looked at. The ones beside it are drawn, and wait. */
export const PanelContext = createContext<{ on: boolean } | null>(null);
export const usePanel = () => useContext(PanelContext);

/** One of the bars of a field that is open, chosen with a press or a stroke. */
export interface Picked {
  day: string;
  /** Its number, and its time in words. */
  text: string;
  when: string;
}

export interface Field {
  /** Grown to the whole window. */
  open: boolean;
  picked: Picked | null;
  pick?: (picked: Picked | null) => void;
}

/** How a field draws its numbers. Null outside a field. */
export const FieldContext = createContext<Field | null>(null);
export const useField = () => useContext(FieldContext);
export const CLOSED: Field = { open: false, picked: null };
