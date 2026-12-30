/* The pages and pieces of the simple view that are for several people. */
import Connect from "./Connect";
import Links from "./Links";
import NewPassword from "./NewPassword";
import { OwnPassword, People } from "./People";
import PersonSees from "./PersonSees";
import ReportShare from "./ReportShare";
import Share from "./Share";
import ShowSomebody from "./ShowSomebody";

export default {
  pages: { share: Share, links: Links, person: PersonSees, connect: Connect, "new-password": NewPassword },
  ShowSomebody,
  ReportShare,
  OwnPassword,
  People,
};
