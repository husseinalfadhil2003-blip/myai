"""Write the openWakeWord training config for Sain's wake word."""
import sys
import yaml

work, phrase, n, steps = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
config = yaml.safe_load(open(f"{work}/openwakeword/examples/custom_model.yml"))
config.update({
    "target_phrase": [phrase],
    "model_name": phrase.replace(" ", "_"),
    "custom_negative_phrases": ["hey", "say", "sane", "saying", "same", "sign", "hey siri",
                                "hey sam", "hussain", "insane", "hey dan", "hey seen"],
    "n_samples": n,
    "n_samples_val": max(500, n // 5),
    "steps": steps,
    "tts_batch_size": 25,
    "augmentation_batch_size": 16,
    "piper_sample_generator_path": f"{work}/piper-sample-generator",
    "output_dir": f"{work}/my_custom_model",
    "rir_paths": [f"{work}/mit_rirs"],
    "background_paths": [f"{work}/background"],
    "background_paths_duplication_rate": [1],
    "false_positive_validation_data_path": f"{work}/validation_set_features.npy",
    "feature_data_files": {"ACAV100M_sample": f"{work}/openwakeword_features_ACAV100M_2000_hrs_16bit.npy"},
    "target_accuracy": 0.7,
    "target_recall": 0.5,
    "target_false_positives_per_hour": 0.2,
    "max_negative_weight": 3000,
})
yaml.safe_dump(config, open(f"{work}/my_model.yaml", "w"))
print(yaml.safe_dump(config))
