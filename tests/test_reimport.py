import os
import subprocess
import sys
import unittest
from unittest.mock import Mock, mock_open, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
import harvester


class ReimportTests(unittest.TestCase):
    def setUp(self):
        cls = getattr(harvester, "HarvesterBL", None) or harvester.HarvesterOFS
        self.worker = cls.__new__(cls)
        self.worker.organization = "org"
        self.worker.api_base_url = "https://example.invalid/api"
        self.worker.api_token = "token"
        self.worker.datasets_file_path = "datasets.json"
        self.worker.session = Mock()
        self.worker.session.put.return_value = Mock(status_code=204, text="")
        self.worker.session.post.return_value = Mock(status_code=201, text='"new-id"')
        self.worker.fetch_datasets_from_api = Mock(return_value=[
            {"identifiers": ["old"], "modified": "2020-01-01T00:00:00+00:00", "themes": ["fresh"]},
            {"identifiers": ["no-date"], "themes": ["current"]},
            {"identifiers": ["new"], "themes": ["new"]},
        ])
        self.worker.get_all_existing_datasets = Mock(return_value=[
            {"id": "old-id", "identifiers": ["old"]},
            {"id": "no-date-id", "identifiers": ["no-date"]},
            {"id": "absent-id", "identifiers": ["absent"]},
        ])
        self.worker._delete_one_dataset = Mock(side_effect=lambda identifier, dataset_id: {
            "status": "deleted", "identifier": identifier, "dataset_id": dataset_id,
        })
        self.worker.change_level_i14y = Mock()
        self.worker.change_status_i14y = Mock()
        self.worker.save_data = Mock()

    @patch("builtins.open", new_callable=mock_open)
    def test_reimport_puts_all_existing_source_datasets_only(self, _open):
        with patch.object(harvester, "UPDATE_ALL", True):
            self.worker.harvest(reimport_existing=True)

        self.assertEqual(self.worker.session.put.call_count, 2)
        puts = {c.args[0]: c.kwargs["json"] for c in self.worker.session.put.call_args_list}
        self.assertEqual(puts, {
            "https://example.invalid/api/datasets/old-id": {
                "data": {"identifiers": ["old"], "modified": "2020-01-01T00:00:00+00:00", "themes": ["fresh"]},
            },
            "https://example.invalid/api/datasets/no-date-id": {
                "data": {"identifiers": ["no-date"], "themes": ["current"]},
            },
        })
        self.worker.session.post.assert_not_called()
        self.worker._delete_one_dataset.assert_not_called()
        self.worker.change_level_i14y.assert_not_called()
        self.worker.change_status_i14y.assert_not_called()
        self.assertEqual(self.worker.save_data.call_args.args[0]["updated"],
                         {"old": "old-id", "no-date": "no-date-id"})

    def test_environment_enables_reimport_by_default(self):
        env = dict(os.environ, UPDATE_ALL="true", PYTHONDONTWRITEBYTECODE="1")
        script = "import sys; sys.path.insert(0, 'src'); import harvester; " \
                 "cls = getattr(harvester, 'HarvesterBL', None) or harvester.HarvesterOFS; " \
                 "assert cls.harvest.__defaults__ == (True,)"
        subprocess.run([sys.executable, "-c", script], check=True, env=env,
                       cwd=os.path.join(os.path.dirname(__file__), ".."))

    @patch("builtins.open", new_callable=mock_open)
    def test_normal_harvest_still_creates_and_deletes(self, _open):
        self.worker.harvest(reimport_existing=False)

        self.worker.session.put.assert_not_called()
        self.worker.session.post.assert_called_once()
        self.worker._delete_one_dataset.assert_called_once_with("absent", "absent-id")
        self.worker.change_level_i14y.assert_called_once_with("new-id", "Public")
        self.worker.change_status_i14y.assert_called_once_with("new-id", "Recorded")

    @patch("builtins.open", new_callable=mock_open)
    def test_failed_put_stops_reimport(self, _open):
        self.worker.session.put.side_effect = RuntimeError("PUT failed")
        with self.assertRaisesRegex(RuntimeError, "Dataset processing failed"):
            self.worker.harvest(reimport_existing=True)
        self.worker._delete_one_dataset.assert_not_called()
        self.worker.session.post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
