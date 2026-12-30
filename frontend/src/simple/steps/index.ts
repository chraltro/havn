import type { ComponentType } from "react";
import ChoiceStep from "./ChoiceStep";
import ColumnReviewStep from "./ColumnReviewStep";
import ComposeStep from "./ComposeStep";
import FindingsStep from "./FindingsStep";
import FormStep from "./FormStep";
import MessageStep from "./MessageStep";
import PlanReviewStep from "./PlanReviewStep";
import ProgressStep from "./ProgressStep";
import ProposalStep from "./ProposalStep";
import ReportSetupStep from "./ReportSetupStep";
import ResultStep from "./ResultStep";
import ScheduleStep from "./ScheduleStep";
import type { StepProps } from "./StepShell";
import TablePreviewStep from "./TablePreviewStep";

/** The closed set of components the server may send (COMPONENTS in engine/wizard/steps.py). */
export const STEPS: Record<string, ComponentType<StepProps>> = {
  choice: ChoiceStep,
  form: FormStep,
  progress: ProgressStep,
  column_review: ColumnReviewStep,
  table_preview: TablePreviewStep,
  plan_review: PlanReviewStep,
  proposal: ProposalStep,
  result: ResultStep,
  schedule: ScheduleStep,
  message: MessageStep,
  compose: ComposeStep,
  report_setup: ReportSetupStep,
  findings: FindingsStep,
};
