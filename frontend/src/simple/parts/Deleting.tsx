interface Props {
  /** What goes, and what stays. */
  text: string;
  /** What can go with it, or nothing when it is all said. */
  more?: string | false;
  /** The names behind a count in `more`. */
  about?: string;
  on: boolean;
  change: (on: boolean) => void;
}

/** What the bar says before something is deleted. */
export default function Deleting({ text, more, about, on, change }: Props) {
  return (
    <span className="sv-deleting">
      <span role="alert">{text}</span>
      {more && (
        <label title={about}>
          <input type="checkbox" checked={on} onChange={(e) => change(e.target.checked)} />
          {more}
        </label>
      )}
    </span>
  );
}
