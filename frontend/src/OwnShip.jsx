import BranchDataChanges from "./BranchDataChanges";
import DeployCard from "./DeployCard";

/** Ship for one person: what the branch that is checked out does to the data, and taking it into use. */
export default function OwnShip({ showConfirm, addOutput, onMerged }) {
  return (
    <div className="havn-page havn-own-ship">
      <BranchDataChanges addOutput={addOutput} />
      <DeployCard showConfirm={showConfirm} onDeployed={onMerged} />
    </div>
  );
}
